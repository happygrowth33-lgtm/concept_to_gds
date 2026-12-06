// Shared-K attention score unit: score[h] = sum_i Q[h][i] * K[i].
//
// Scope: QK dot products only. No norm, RoPE, mask, softmax or V path.
// Numeric contract and handshake rules: ../spec.md sections 3 and 5.
`default_nettype none

module qk_score_unit #(
    parameter D           = 256,  // coordinates per vector
    parameter P           = 8,    // coordinates per beat (power of two)
    parameter H           = 4,    // Q heads sharing one K (>= 2)
    parameter OUT_DEPTH   = 2,    // result FIFO depth (power of two, >= 2)
    parameter SCALE_SHIFT = 0     // output = dot * 2^-SCALE_SHIFT
) (
    input  wire                 clk,
    input  wire                 rst,

    input  wire                 q_valid,
    output wire                 q_ready,
    input  wire                 q_last,
    input  wire [H*P*16-1:0]    q_data,

    input  wire                 k_valid,
    output wire                 k_ready,
    input  wire                 k_last,
    input  wire [P*16-1:0]      k_data,

    output wire                 s_valid,
    input  wire                 s_ready,
    output wire [H*32-1:0]      s_data,
    output wire [H-1:0]         s_nonfinite,

    output reg                  err_frame
);
    localparam BEATS = D / P;
    localparam CW    = $clog2(BEATS);
    localparam KW    = P * 16;
    localparam QW    = H * KW;
    localparam ACC_W = 83 + $clog2(D);
    localparam RLAT  = $clog2(ACC_W) + 2;       // rounder latency
    localparam HCW   = $clog2(H + 1);
    localparam CRW   = $clog2(OUT_DEPTH + 1);
    localparam PW    = $clog2(OUT_DEPTH);
    localparam FW    = H * 32 + H;

`ifndef SYNTHESIS
    initial begin
        if (D % P != 0 || (1 << $clog2(P)) != P || P < 2 || H < 2 ||
            (1 << PW) != OUT_DEPTH || OUT_DEPTH < 2 ||
            BEATS < H + RLAT + 3) begin
            $display("qk_score_unit: unsupported parameters D=%0d P=%0d H=%0d OUT_DEPTH=%0d",
                     D, P, H, OUT_DEPTH);
            $finish;
        end
    end
`endif

    // ------------------------------------------------------------------
    // Stream control
    // ------------------------------------------------------------------
    reg  [CW-1:0]  q_cnt;
    reg  [CW-1:0]  k_cnt;
    reg            q_loaded;
    reg  [CRW-1:0] credit;

    wire q_at_start = (q_cnt == {CW{1'b0}});
    wire k_at_start = (k_cnt == {CW{1'b0}});
    wire q_at_end   = (q_cnt == BEATS - 1);
    wire k_at_end   = (k_cnt == BEATS - 1);

    assign q_ready = k_at_start;
    assign k_ready = q_loaded && q_at_start &&
                     (!k_at_start || (!q_valid && credit != {CRW{1'b0}}));

    wire q_fire = q_valid && q_ready;
    wire k_fire = k_valid && k_ready;
    wire s_fire = s_valid && s_ready;
    wire k_take = k_fire && k_at_start;

    always @(posedge clk) begin
        if (rst) begin
            q_cnt     <= {CW{1'b0}};
            k_cnt     <= {CW{1'b0}};
            q_loaded  <= 1'b0;
            err_frame <= 1'b0;
            credit    <= OUT_DEPTH;
        end else begin
            if (q_fire) begin
                q_cnt    <= q_at_end ? {CW{1'b0}} : q_cnt + 1'b1;
                q_loaded <= q_at_end;
                if (q_last != q_at_end) err_frame <= 1'b1;
            end
            if (k_fire) begin
                k_cnt <= k_at_end ? {CW{1'b0}} : k_cnt + 1'b1;
                if (k_last != k_at_end) err_frame <= 1'b1;
            end
            if (k_take && !s_fire)      credit <= credit - 1'b1;
            else if (!k_take && s_fire) credit <= credit + 1'b1;
        end
    end

    // ------------------------------------------------------------------
    // Q store and K beat register (stage S1)
    // ------------------------------------------------------------------
    reg [QW-1:0] qmem [0:BEATS-1];
    reg [QW-1:0] q_rd;
    reg [KW-1:0] k_s1;
    reg          v_s1;
    reg          first_s1;
    reg          last_s1;

    always @(posedge clk) begin
        if (q_fire) qmem[q_cnt] <= q_data;
        if (k_fire) begin
            q_rd     <= qmem[k_cnt];
            k_s1     <= k_data;
            first_s1 <= k_at_start;
            last_s1  <= k_at_end;
        end
        v_s1 <= rst ? 1'b0 : k_fire;
    end

    // ------------------------------------------------------------------
    // Heads
    // ------------------------------------------------------------------
    wire [H-1:0]        h_valid;
    wire [H-1:0]        h_nf;
    wire [H*ACC_W-1:0]  h_acc;

    genvar h;
    generate
        for (h = 0; h < H; h = h + 1) begin : g_head
            qk_head #(
                .P     (P),
                .ACC_W (ACC_W)
            ) u_head (
                .clk       (clk),
                .rst       (rst),
                .in_valid  (v_s1),
                .in_first  (first_s1),
                .in_last   (last_s1),
                .k_flat    (k_s1),
                .q_flat    (q_rd[h*KW +: KW]),
                .out_valid (h_valid[h]),
                .out_acc   (h_acc[h*ACC_W +: ACC_W]),
                .out_nf    (h_nf[h])
            );
        end
    endgenerate

    // ------------------------------------------------------------------
    // One shared binary32 rounder, heads converted serially (head 0 first).
    // Consecutive frames complete at least BEATS cycles apart, which is
    // longer than the conversion (checked above), so nothing overlaps.
    // ------------------------------------------------------------------
    reg  [H*ACC_W-1:0] conv_sr;
    reg  [HCW-1:0]     conv_left;
    reg  [H-1:0]       nf_lat;

    always @(posedge clk) begin
        if (rst) begin
            conv_left <= {HCW{1'b0}};
        end else if (h_valid[0]) begin
            conv_sr   <= h_acc;
            nf_lat    <= h_nf;
            conv_left <= H;
        end else if (conv_left != {HCW{1'b0}}) begin
            conv_sr   <= conv_sr >> ACC_W;
            conv_left <= conv_left - 1'b1;
        end
    end

    wire        r_valid;
    wire [31:0] r_data;

    qk_fx2fp32 #(
        .W           (ACC_W),
        .FRAC        (48),
        .SCALE_SHIFT (SCALE_SHIFT)
    ) u_round (
        .clk       (clk),
        .rst       (rst),
        .in_valid  (conv_left != {HCW{1'b0}}),
        .in_data   (conv_sr[ACC_W-1:0]),
        .out_valid (r_valid),
        .out_data  (r_data)
    );

    reg [H*32-1:0] res_sr;
    reg [HCW-1:0]  res_cnt;
    reg            push;

    always @(posedge clk) begin
        push <= 1'b0;
        if (rst) begin
            res_cnt <= {HCW{1'b0}};
        end else if (r_valid) begin
            res_sr <= {r_data, res_sr[H*32-1:32]};
            if (res_cnt == H - 1) begin
                res_cnt <= {HCW{1'b0}};
                push    <= 1'b1;
            end else begin
                res_cnt <= res_cnt + 1'b1;
            end
        end
    end

    // ------------------------------------------------------------------
    // Result FIFO. Space is reserved by `credit` when a K frame starts,
    // so a push never finds the FIFO full.
    // ------------------------------------------------------------------
    reg [FW-1:0]  fifo [0:OUT_DEPTH-1];
    reg [PW-1:0]  wr_ptr;
    reg [PW-1:0]  rd_ptr;
    reg [CRW-1:0] fill;

    always @(posedge clk) begin
        if (push) fifo[wr_ptr] <= {nf_lat, res_sr};
        if (rst) begin
            wr_ptr <= {PW{1'b0}};
            rd_ptr <= {PW{1'b0}};
            fill   <= {CRW{1'b0}};
        end else begin
            if (push)   wr_ptr <= wr_ptr + 1'b1;
            if (s_fire) rd_ptr <= rd_ptr + 1'b1;
            if (push && !s_fire)      fill <= fill + 1'b1;
            else if (!push && s_fire) fill <= fill - 1'b1;
        end
    end

    wire [FW-1:0] fifo_head = fifo[rd_ptr];

    assign s_valid     = (fill != {CRW{1'b0}});
    assign s_data      = fifo_head[H*32-1:0];
    assign s_nonfinite = fifo_head[FW-1:H*32];
endmodule

`default_nettype wire
