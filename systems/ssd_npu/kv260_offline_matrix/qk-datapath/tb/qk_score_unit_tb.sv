// Self-checking testbench for qk_score_unit.
// Stimulus and expected values come from tb/gen_vectors.py (oracle only).
//
// plusargs: +vecdir=<dir> +mode=<0..3> +seed=<n> +bad_last=<0|1>
//   mode 0: no stalls            mode 1: random source gaps and sink stalls
//   mode 2: heavy back-pressure  mode 3: starved K/Q source
`timescale 1ns/1ps

module qk_score_unit_tb;
    parameter D    = 256;
    parameter P    = 8;
    parameter H    = 4;
    parameter MAXF = 2048;

    localparam BEATS = D / P;
    localparam KW    = P * 16;
    localparam QW    = H * P * 16;
    localparam EW    = H * 32 + H;

    reg clk = 1'b0;
    reg rst = 1'b1;
    always #2.5 clk = ~clk;

    reg           q_valid = 1'b0;
    wire          q_ready;
    reg           q_last  = 1'b0;
    reg  [QW-1:0] q_data  = {QW{1'b0}};
    reg           k_valid = 1'b0;
    wire          k_ready;
    reg           k_last  = 1'b0;
    reg  [KW-1:0] k_data  = {KW{1'b0}};
    wire          s_valid;
    reg           s_ready = 1'b0;
    wire [H*32-1:0] s_data;
    wire [H-1:0]  s_nonfinite;
    wire          err_frame;

    qk_score_unit #(.D(D), .P(P), .H(H)) dut (
        .clk(clk), .rst(rst),
        .q_valid(q_valid), .q_ready(q_ready), .q_last(q_last), .q_data(q_data),
        .k_valid(k_valid), .k_ready(k_ready), .k_last(k_last), .k_data(k_data),
        .s_valid(s_valid), .s_ready(s_ready), .s_data(s_data),
        .s_nonfinite(s_nonfinite), .err_frame(err_frame)
    );

    reg [31:0]   meta  [0:1];
    reg [3:0]    plan  [0:MAXF-1];
    reg [QW-1:0] qmem  [0:MAXF*BEATS-1];
    reg [KW-1:0] kmem  [0:MAXF*BEATS-1];
    reg [EW-1:0] expm  [0:MAXF-1];

    string  vecdir;
    string  fn;
    integer mode;
    integer seed;
    integer bad_last;
    integer nframes;

    initial begin
        if (!$value$plusargs("vecdir=%s", vecdir)) vecdir = "build/vec";
        if (!$value$plusargs("mode=%d", mode)) mode = 0;
        if (!$value$plusargs("seed=%d", seed)) seed = 1;
        if (!$value$plusargs("bad_last=%d", bad_last)) bad_last = 0;
        fn = {vecdir, "/meta.hex"}; $readmemh(fn, meta);
        fn = {vecdir, "/plan.hex"}; $readmemh(fn, plan);
        fn = {vecdir, "/q.hex"};    $readmemh(fn, qmem);
        fn = {vecdir, "/k.hex"};    $readmemh(fn, kmem);
        fn = {vecdir, "/exp.hex"};  $readmemh(fn, expm);
        nframes = meta[0];
        if (nframes > MAXF) begin
            $display("RESULT FAIL too many frames %0d", nframes);
            $finish;
        end
        repeat (6) @(posedge clk);
        rst <= 1'b0;
    end

    // xorshift32 for stall patterns
    reg [31:0] rnd;
    reg [31:0] rx;
    always @(posedge clk) begin
        if (rst) begin
            rnd <= seed | 32'h1;
        end else begin
            rx = rnd;
            rx = rx ^ (rx << 13);
            rx = rx ^ (rx >> 17);
            rx = rx ^ (rx << 5);
            rnd <= rx;
        end
    end

    wire go_src = (mode == 1) ? rnd[0] :
                  (mode == 3) ? (rnd[6:4] == 3'd0) : 1'b1;
    wire go_snk = (mode == 1) ? rnd[9] :
                  (mode == 2) ? (rnd[14:12] == 3'd0) : 1'b1;

    always @(posedge clk) s_ready <= rst ? 1'b0 : go_snk;

    // ------------------------------------------------------------------
    // Source: ph 0 decide, 1 Q frame, 2 K frames, 3 done
    // ------------------------------------------------------------------
    integer ph, fidx, qidx, beat;
    integer fi, nb;
    reg     stay;

    always @(posedge clk) begin
        if (rst) begin
            ph <= 0; fidx <= 0; qidx <= 0; beat <= 0;
            q_valid <= 1'b0; k_valid <= 1'b0;
        end else begin
            case (ph)
            0: begin
                beat <= 0;
                if (fidx >= nframes)      ph <= 3;
                else if (plan[fidx][0])   ph <= 1;
                else                      ph <= 2;
            end
            1: begin
                nb = beat; stay = 1'b1;
                if (q_valid && q_ready) begin
                    if (beat == BEATS - 1) begin
                        stay = 1'b0; nb = 0;
                        qidx <= qidx + 1;
                        ph <= 2;
                    end else begin
                        nb = beat + 1;
                    end
                end
                beat <= nb;
                if (!stay) begin
                    q_valid <= 1'b0;
                end else if (!q_valid || q_ready) begin
                    if (go_src) begin
                        q_valid <= 1'b1;
                        q_data  <= qmem[qidx*BEATS + nb];
                        q_last  <= (nb == BEATS - 1);
                    end else begin
                        q_valid <= 1'b0;
                    end
                end
            end
            2: begin
                fi = fidx; nb = beat; stay = 1'b1;
                if (k_valid && k_ready) begin
                    if (beat == BEATS - 1) begin
                        fi = fidx + 1; nb = 0;
                        if (fi >= nframes) begin
                            ph <= 3; stay = 1'b0;
                        end else if (plan[fi][0]) begin
                            ph <= 1; stay = 1'b0;
                        end
                    end else begin
                        nb = beat + 1;
                    end
                end
                fidx <= fi;
                beat <= nb;
                if (!stay) begin
                    k_valid <= 1'b0;
                end else if (!k_valid || k_ready) begin
                    if (go_src) begin
                        k_valid <= 1'b1;
                        k_data  <= kmem[fi*BEATS + nb];
                        k_last  <= (nb == BEATS - 1) ^ ((bad_last != 0) && fi == 0 && nb == 0);
                    end else begin
                        k_valid <= 1'b0;
                    end
                end
            end
            default: begin
                q_valid <= 1'b0;
                k_valid <= 1'b0;
            end
            endcase
        end
    end

    // ------------------------------------------------------------------
    // Monitor
    // ------------------------------------------------------------------
    integer oidx       = 0;
    integer errors     = 0;
    integer proto_errs = 0;
    integer cyc        = 0;
    integer first_k    = -1;
    integer last_k     = -1;
    reg           prev_sv = 1'b0;
    reg           prev_sr = 1'b0;
    reg  [EW-1:0] prev_sd = {EW{1'b0}};
    wire [EW-1:0] s_word  = {s_nonfinite, s_data};

    always @(posedge clk) begin
        cyc <= cyc + 1;
        if (!rst) begin
            if (k_valid && k_ready) begin
                if (first_k < 0) first_k <= cyc;
                last_k <= cyc;
            end
            if (s_valid && s_ready) begin
                if (oidx >= nframes) begin
                    errors = errors + 1;
                    $display("EXTRA output %h", s_word);
                end else if (s_word !== expm[oidx]) begin
                    errors = errors + 1;
                    if (errors <= 20)
                        $display("MISMATCH frame %0d got %h expected %h", oidx, s_word, expm[oidx]);
                end
                oidx <= oidx + 1;
            end
            if (prev_sv && !prev_sr && (!s_valid || s_word !== prev_sd)) begin
                proto_errs = proto_errs + 1;
                $display("PROTOCOL s_* changed while stalled at cycle %0d", cyc);
            end
            prev_sv <= s_valid;
            prev_sr <= s_ready;
            prev_sd <= s_word;

            if (ph == 3 && oidx == nframes) begin
                if (errors == 0 && proto_errs == 0 && err_frame == (bad_last != 0))
                    $display("RESULT PASS P=%0d mode=%0d frames=%0d k_cycles=%0d total_cycles=%0d err_frame=%0d",
                             P, mode, nframes, last_k - first_k + 1, cyc, err_frame);
                else
                    $display("RESULT FAIL P=%0d mode=%0d errors=%0d proto=%0d err_frame=%0d",
                             P, mode, errors, proto_errs, err_frame);
                $finish;
            end
            if (cyc > 40 * MAXF * BEATS) begin
                $display("RESULT FAIL timeout: %0d of %0d results", oidx, nframes);
                $finish;
            end
        end
    end
endmodule
