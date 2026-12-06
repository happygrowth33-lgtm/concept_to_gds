`timescale 1ns / 1ps
`default_nettype none

// Multi-outstanding 128-bit AXI4 Read Responder with protocol assertions,
// seeded ARREADY/RVALID stalls, and programmable RRESP/RLAST fault injection.
module axi4_hp_responder #(
    parameter integer LANE = 0
) (
    input  wire         clk,
    input  wire         resetn,
    input  wire [31:0]  stall_seed,
    input  wire [1:0]   fault_mode,   // 0: normal, 1: RRESP SLVERR, 2: early RLAST, 3: late RLAST (+3 extra beats)
    input  wire [15:0]  fault_on_ar,  // Trigger fault on this accepted AR index (0-based within run)
    input  wire         clear_stats,

    input  wire [31:0]  araddr,
    input  wire [7:0]   arlen,
    input  wire [2:0]   arsize,
    input  wire [1:0]   arburst,
    input  wire         arvalid,
    output wire         arready,
    output reg  [127:0] rdata,
    output reg  [1:0]   rresp,
    output reg          rlast,
    output reg          rvalid,
    input  wire         rready,

    output reg  [31:0]  ar_count,
    output reg  [31:0]  r_beat_count
);
    function [31:0] pattern_u32(input integer ln, input [31:0] addr);
        reg [31:0] x;
        begin
            x = addr ^ ((ln != 0) ? 32'hA5A5_F00D : 32'h5A5A_0FF3);
            x = x ^ (x << 13);
            x = x ^ (x >> 17);
            x = x ^ (x << 5);
            pattern_u32 = x + 32'h9E37_79B9;
        end
    endfunction

    function [127:0] pattern_beat(input integer ln, input [31:0] addr);
        begin
            pattern_beat = {
                pattern_u32(ln, addr + 32'd12),
                pattern_u32(ln, addr + 32'd8),
                pattern_u32(ln, addr + 32'd4),
                pattern_u32(ln, addr + 32'd0)
            };
        end
    endfunction

    reg [31:0] lfsr;
    wire stall_en = (stall_seed != 32'd0);
    assign arready = resetn && (!stall_en || (lfsr[2:0] != 3'b111)) && (q_count < 5'd16);

    // Queue of accepted AR bursts: {fault_type[1:0], total_beats_to_send[8:0], base_addr[31:0]}
    reg [42:0] ar_q [0:15];
    reg [3:0]  q_wr, q_rd;
    reg [4:0]  q_count;

    reg        active_burst;
    reg [31:0] cur_raddr;
    reg [8:0]  rem_rbeats;
    reg [1:0]  cur_fault;
    reg [3:0]  lat_wait;

    // AXI4 protocol stability monitor on AR
    reg        prev_ar_stall;
    reg [31:0] prev_araddr;
    reg [7:0]  prev_arlen;

    wire ar_fire = resetn && arvalid && arready;
    wire r_fire  = resetn && rvalid && rready;

    wire [32:0] last_addr = {1'b0, araddr} + ({25'd0, arlen} << 4);
    wire [1:0]  this_fault = (ar_count[15:0] == fault_on_ar) ? fault_mode : 2'd0;
    wire [8:0]  norm_beats = {1'b0, arlen} + 9'd1;
    wire [8:0]  send_beats = (this_fault == 2'd2 && norm_beats > 9'd1) ? (norm_beats - 9'd1) :
                             (this_fault == 2'd3)                      ? (norm_beats + 9'd3) :
                                                                         norm_beats;

    wire want_r_beat = active_burst && (lat_wait == 4'd0) &&
                       (!stall_en || (lfsr[5:4] != 2'b11));

    always @(posedge clk) begin
        if (!resetn || clear_stats) begin
            lfsr          <= stall_seed ^ (LANE ? 32'hF00D_1234 : 32'h1234_F00D);
            q_wr          <= 4'd0;
            q_rd          <= 4'd0;
            q_count       <= 5'd0;
            active_burst  <= 1'b0;
            cur_raddr     <= 32'd0;
            rem_rbeats    <= 9'd0;
            cur_fault     <= 2'd0;
            lat_wait      <= 4'd0;
            rvalid        <= 1'b0;
            rdata         <= 128'd0;
            rresp         <= 2'b00;
            rlast         <= 1'b0;
            ar_count      <= 32'd0;
            r_beat_count  <= 32'd0;
            prev_ar_stall <= 1'b0;
            prev_araddr   <= 32'd0;
            prev_arlen    <= 8'd0;
        end else begin
            lfsr <= {lfsr[30:0], lfsr[31] ^ lfsr[21] ^ lfsr[1] ^ lfsr[0] ^ 1'b1};

            if (prev_ar_stall) begin
                if (!arvalid || araddr !== prev_araddr || arlen !== prev_arlen) begin
                    $display("FAIL [HP%0d]: AR channel changed while stalled", LANE);
                    $fatal(1);
                end
            end
            prev_ar_stall <= arvalid && !arready;
            prev_araddr   <= araddr;
            prev_arlen    <= arlen;

            if (arvalid) begin
                if (araddr[31] || araddr[3:0] != 4'b0 || arsize != 3'b100 || arburst != 2'b01) begin
                    $display("FAIL [HP%0d]: Illegal AR attributes addr=%h size=%0d burst=%0d",
                             LANE, araddr, arsize, arburst);
                    $fatal(1);
                end
                if (last_addr[31:12] != araddr[31:12] || last_addr > 33'h0_7fff_fff0) begin
                    $display("FAIL [HP%0d]: AR burst crossed 4 KiB or DDR_LOW addr=%h len=%0d",
                             LANE, araddr, arlen);
                    $fatal(1);
                end
            end

            if (ar_fire) begin
                ar_q[q_wr] <= {this_fault, send_beats, araddr};
                q_wr       <= q_wr + 4'd1;
                ar_count   <= ar_count + 32'd1;
            end

            if (r_fire) begin
                rvalid       <= 1'b0;
                r_beat_count <= r_beat_count + 32'd1;
                if (rem_rbeats == 9'd0) begin
                    if (!stall_en && (q_count != 5'd0)) begin
                        // Pipelined DDR burst handoff when next AR was already queued ahead of time
                        {cur_fault, rem_rbeats, cur_raddr} <= ar_q[q_rd];
                        q_rd         <= q_rd + 4'd1;
                        active_burst <= 1'b1;
                    end else begin
                        active_burst <= 1'b0;
                    end
                end
            end

            if (!active_burst && (q_count != 5'd0) && !rvalid) begin
                {cur_fault, rem_rbeats, cur_raddr} <= ar_q[q_rd];
                q_rd         <= q_rd + 4'd1;
                active_burst <= 1'b1;
                lat_wait     <= stall_en ? {2'b00, lfsr[7:6]} : 4'd8;
            end else if (active_burst && lat_wait != 4'd0 && !rvalid) begin
                lat_wait <= lat_wait - 4'd1;
            end else if ((!rvalid || r_fire) && active_burst && (rem_rbeats != 9'd0) &&
                         (lat_wait == 4'd0) && want_r_beat) begin
                rvalid     <= 1'b1;
                rdata      <= pattern_beat(LANE, cur_raddr);
                rresp      <= (cur_fault == 2'd1 && rem_rbeats == 9'd1) ? 2'b10 : 2'b00;
                rlast      <= (rem_rbeats == 9'd1);
                cur_raddr  <= cur_raddr + 32'd16;
                rem_rbeats <= rem_rbeats - 9'd1;
            end else if (r_fire && (rem_rbeats == 9'd0) && !stall_en && (q_count != 5'd0)) begin
                // Zero-bubble first beat of next pipelined burst
                rvalid     <= 1'b1;
                rdata      <= pattern_beat(LANE, ar_q[q_rd][31:0]);
                rresp      <= (ar_q[q_rd][42:41] == 2'd1 && ar_q[q_rd][40:32] == 9'd1) ? 2'b10 : 2'b00;
                rlast      <= (ar_q[q_rd][40:32] == 9'd1);
                cur_fault  <= ar_q[q_rd][42:41];
                cur_raddr  <= ar_q[q_rd][31:0] + 32'd16;
                rem_rbeats <= ar_q[q_rd][40:32] - 9'd1;
            end

            case ({ar_fire, ((!active_burst && (q_count != 5'd0) && !rvalid) ||
                             (r_fire && (rem_rbeats == 9'd0) && !stall_en && (q_count != 5'd0)))})
                2'b10: q_count <= q_count + 5'd1;
                2'b01: q_count <= q_count - 5'd1;
                default: ;
            endcase
        end
    end
endmodule


module kv_hp_transport_tb;
    reg clk = 1'b0;
    always #2.5 clk = ~clk; // 200 MHz (5.0 ns period)

    reg         resetn = 1'b0;
    reg  [5:0]  s_axi_awaddr = 6'd0;
    reg         s_axi_awvalid = 1'b0;
    wire        s_axi_awready;
    reg  [31:0] s_axi_wdata = 32'd0;
    reg  [3:0]  s_axi_wstrb = 4'hf;
    reg         s_axi_wvalid = 1'b0;
    wire        s_axi_wready;
    wire [1:0]  s_axi_bresp;
    wire        s_axi_bvalid;
    reg         s_axi_bready = 1'b1;
    reg  [5:0]  s_axi_araddr = 6'd0;
    reg         s_axi_arvalid = 1'b0;
    wire        s_axi_arready;
    wire [31:0] s_axi_rdata;
    wire [1:0]  s_axi_rresp;
    wire        s_axi_rvalid;
    reg         s_axi_rready = 1'b1;

    wire [31:0]  hp0_araddr, hp1_araddr;
    wire [7:0]   hp0_arlen, hp1_arlen;
    wire [2:0]   hp0_arsize, hp1_arsize;
    wire [1:0]   hp0_arburst, hp1_arburst;
    wire         hp0_arvalid, hp1_arvalid;
    wire         hp0_arready, hp1_arready;
    wire [127:0] hp0_rdata, hp1_rdata;
    wire [1:0]   hp0_rresp, hp1_rresp;
    wire         hp0_rlast, hp1_rlast;
    wire         hp0_rvalid, hp1_rvalid;
    wire         hp0_rready, hp1_rready;

    wire         s0_valid, s1_valid;
    wire [127:0] s0_data, s1_data;
    reg          s0_ready = 1'b1, s1_ready = 1'b1;

    reg  [31:0] stall_seed = 32'd0;
    reg  [1:0]  fault_mode0 = 2'd0, fault_mode1 = 2'd0;
    reg  [15:0] fault_idx0 = 16'd0, fault_idx1 = 16'd0;
    reg         clear_mem_stats = 1'b0;
    wire [31:0] ar_cnt0, r_cnt0, ar_cnt1, r_cnt1;

    kv_hp_dual_reader #(
        .MAX_BURST_BEATS(16),
        .MAX_OUTSTANDING(8),
        .FIFO_DEPTH(128),
        .ENABLE_COMPUTE_PORT(1)
    ) dut (
        .clk               (clk),
        .resetn            (resetn),
        .s_axi_awaddr      (s_axi_awaddr),
        .s_axi_awprot      (3'b000),
        .s_axi_awvalid     (s_axi_awvalid),
        .s_axi_awready     (s_axi_awready),
        .s_axi_wdata       (s_axi_wdata),
        .s_axi_wstrb       (s_axi_wstrb),
        .s_axi_wvalid      (s_axi_wvalid),
        .s_axi_wready      (s_axi_wready),
        .s_axi_bresp       (s_axi_bresp),
        .s_axi_bvalid      (s_axi_bvalid),
        .s_axi_bready      (s_axi_bready),
        .s_axi_araddr      (s_axi_araddr),
        .s_axi_arprot      (3'b000),
        .s_axi_arvalid     (s_axi_arvalid),
        .s_axi_arready     (s_axi_arready),
        .s_axi_rdata       (s_axi_rdata),
        .s_axi_rresp       (s_axi_rresp),
        .s_axi_rvalid      (s_axi_rvalid),
        .s_axi_rready      (s_axi_rready),
        .m_axi_hp0_araddr  (hp0_araddr),
        .m_axi_hp0_arlen   (hp0_arlen),
        .m_axi_hp0_arsize  (hp0_arsize),
        .m_axi_hp0_arburst (hp0_arburst),
        .m_axi_hp0_arprot  (),
        .m_axi_hp0_arcache (),
        .m_axi_hp0_arlock  (),
        .m_axi_hp0_aruser  (),
        .m_axi_hp0_arqos   (),
        .m_axi_hp0_arvalid (hp0_arvalid),
        .m_axi_hp0_arready (hp0_arready),
        .m_axi_hp0_rdata   (hp0_rdata),
        .m_axi_hp0_rresp   (hp0_rresp),
        .m_axi_hp0_rlast   (hp0_rlast),
        .m_axi_hp0_rvalid  (hp0_rvalid),
        .m_axi_hp0_rready  (hp0_rready),
        .m_axi_hp1_araddr  (hp1_araddr),
        .m_axi_hp1_arlen   (hp1_arlen),
        .m_axi_hp1_arsize  (hp1_arsize),
        .m_axi_hp1_arburst (hp1_arburst),
        .m_axi_hp1_arprot  (),
        .m_axi_hp1_arcache (),
        .m_axi_hp1_arlock  (),
        .m_axi_hp1_aruser  (),
        .m_axi_hp1_arqos   (),
        .m_axi_hp1_arvalid (hp1_arvalid),
        .m_axi_hp1_arready (hp1_arready),
        .m_axi_hp1_rdata   (hp1_rdata),
        .m_axi_hp1_rresp   (hp1_rresp),
        .m_axi_hp1_rlast   (hp1_rlast),
        .m_axi_hp1_rvalid  (hp1_rvalid),
        .m_axi_hp1_rready  (hp1_rready),
        .s0_valid          (s0_valid),
        .s0_data           (s0_data),
        .s0_ready          (s0_ready),
        .s1_valid          (s1_valid),
        .s1_data           (s1_data),
        .s1_ready          (s1_ready)
    );

    axi4_hp_responder #(.LANE(0)) mem0 (
        .clk(clk), .resetn(resetn), .stall_seed(stall_seed),
        .fault_mode(fault_mode0), .fault_on_ar(fault_idx0), .clear_stats(clear_mem_stats),
        .araddr(hp0_araddr), .arlen(hp0_arlen), .arsize(hp0_arsize), .arburst(hp0_arburst),
        .arvalid(hp0_arvalid), .arready(hp0_arready),
        .rdata(hp0_rdata), .rresp(hp0_rresp), .rlast(hp0_rlast), .rvalid(hp0_rvalid), .rready(hp0_rready),
        .ar_count(ar_cnt0), .r_beat_count(r_cnt0)
    );

    axi4_hp_responder #(.LANE(1)) mem1 (
        .clk(clk), .resetn(resetn), .stall_seed(stall_seed ^ 32'h55AA_55AA),
        .fault_mode(fault_mode1), .fault_on_ar(fault_idx1), .clear_stats(clear_mem_stats),
        .araddr(hp1_araddr), .arlen(hp1_arlen), .arsize(hp1_arsize), .arburst(hp1_arburst),
        .arvalid(hp1_arvalid), .arready(hp1_arready),
        .rdata(hp1_rdata), .rresp(hp1_rresp), .rlast(hp1_rlast), .rvalid(hp1_rvalid), .rready(hp1_rready),
        .ar_count(ar_cnt1), .r_beat_count(r_cnt1)
    );

    // Independent stream scoreboard & backpressure driver
    reg        sb_enable = 1'b0;
    reg [31:0] sb_addr0 = 32'd0, sb_addr1 = 32'd0;
    reg [31:0] sb_beats0 = 32'd0, sb_beats1 = 32'd0;
    reg [31:0] sb_lfsr = 32'h1;
    reg        prev_s0_stall = 1'b0, prev_s1_stall = 1'b0;
    reg [127:0] prev_s0_data = 128'd0, prev_s1_data = 128'd0;
    reg [15:0] cyc_mod = 16'd0;

    always @(posedge clk) begin
        if (!resetn || clear_mem_stats) begin
            sb_beats0     <= 32'd0;
            sb_beats1     <= 32'd0;
            prev_s0_stall <= 1'b0;
            prev_s1_stall <= 1'b0;
            s0_ready      <= 1'b1;
            s1_ready      <= 1'b1;
            cyc_mod       <= 16'd0;
        end else begin
            cyc_mod <= cyc_mod + 16'd1;
            sb_lfsr <= {sb_lfsr[30:0], sb_lfsr[31] ^ sb_lfsr[21] ^ sb_lfsr[1] ^ sb_lfsr[0] ^ 1'b1};
            if (stall_seed == 32'd0) begin
                s0_ready <= 1'b1;
                s1_ready <= 1'b1;
            end else begin
                // Asymmetric independent backpressure + periodic 32-cycle deep stall window
                s0_ready <= (cyc_mod[7:5] != 3'b011) && (sb_lfsr[1:0] != 2'b00);
                s1_ready <= (cyc_mod[7:5] != 3'b110) && (sb_lfsr[4:2] != 3'b111);
            end

            if (sb_enable) begin
                if (prev_s0_stall && (!s0_valid || s0_data !== prev_s0_data)) begin
                    $display("FAIL [S0]: Stream failed to retain data across backpressure");
                    $fatal(1);
                end
                if (prev_s1_stall && (!s1_valid || s1_data !== prev_s1_data)) begin
                    $display("FAIL [S1]: Stream failed to retain data across backpressure");
                    $fatal(1);
                end
                prev_s0_stall <= s0_valid && !s0_ready;
                prev_s0_data  <= s0_data;
                prev_s1_stall <= s1_valid && !s1_ready;
                prev_s1_data  <= s1_data;

                if (s0_valid && s0_ready) begin
                    if (s0_data !== mem0.pattern_beat(0, sb_addr0)) begin
                        $display("FAIL [S0]: Data mismatch at addr=%h got=%h exp=%h",
                                 sb_addr0, s0_data, mem0.pattern_beat(0, sb_addr0));
                        $fatal(1);
                    end
                    sb_addr0  <= sb_addr0 + 32'd16;
                    sb_beats0 <= sb_beats0 + 32'd1;
                end
                if (s1_valid && s1_ready) begin
                    if (s1_data !== mem1.pattern_beat(1, sb_addr1)) begin
                        $display("FAIL [S1]: Data mismatch at addr=%h got=%h exp=%h",
                                 sb_addr1, s1_data, mem1.pattern_beat(1, sb_addr1));
                        $fatal(1);
                    end
                    sb_addr1  <= sb_addr1 + 32'd16;
                    sb_beats1 <= sb_beats1 + 32'd1;
                end
            end else begin
                prev_s0_stall <= 1'b0;
                prev_s1_stall <= 1'b0;
            end
        end
    end

    task csr_write(input [5:0] addr, input [31:0] data, input [3:0] strb, output [1:0] resp);
        begin
            @(posedge clk);
            s_axi_awaddr  <= addr;
            s_axi_awvalid <= 1'b1;
            s_axi_wdata   <= data;
            s_axi_wstrb   <= strb;
            s_axi_wvalid  <= 1'b1;
            begin : wait_aww
                reg aw_done, w_done;
                aw_done = 1'b0;
                w_done  = 1'b0;
                while (!aw_done || !w_done) begin
                    @(posedge clk);
                    if (s_axi_awvalid && s_axi_awready) begin
                        s_axi_awvalid <= 1'b0;
                        aw_done = 1'b1;
                    end
                    if (s_axi_wvalid && s_axi_wready) begin
                        s_axi_wvalid <= 1'b0;
                        w_done = 1'b1;
                    end
                end
            end
            while (!s_axi_bvalid) @(posedge clk);
            resp = s_axi_bresp;
            @(posedge clk);
        end
    endtask

    task csr_write_ok(input [5:0] addr, input [31:0] data);
        reg [1:0] resp;
        begin
            csr_write(addr, data, 4'hf, resp);
            if (resp !== 2'b00) begin
                $display("FAIL: Expected OKAY on CSR write %h=%h, got %b", addr, data, resp);
                $fatal(1);
            end
        end
    endtask

    task csr_write_err(input [5:0] addr, input [31:0] data, input [3:0] strb);
        reg [1:0] resp;
        begin
            csr_write(addr, data, strb, resp);
            if (resp !== 2'b10) begin
                $display("FAIL: Expected SLVERR on CSR write %h=%h strb=%h, got %b", addr, data, strb, resp);
                $fatal(1);
            end
        end
    endtask

    task csr_read(input [5:0] addr, output [31:0] data);
        begin
            @(posedge clk);
            s_axi_araddr  <= addr;
            s_axi_arvalid <= 1'b1;
            while (!(s_axi_arvalid && s_axi_arready)) @(posedge clk);
            s_axi_arvalid <= 1'b0;
            while (!s_axi_rvalid) @(posedge clk);
            if (s_axi_rresp !== 2'b00) begin
                $display("FAIL: Unexpected RRESP=%b on CSR read %h", s_axi_rresp, addr);
                $fatal(1);
            end
            data = s_axi_rdata;
            @(posedge clk);
        end
    endtask

    task poll_completion(output [31:0] status_out);
        integer guard;
        begin
            guard = 0;
            status_out = 32'd1;
            while (status_out[0] || !status_out[1]) begin
                csr_read(6'h00, status_out);
                guard = guard + 1;
                if (guard > 200000) begin
                    $display("FAIL: Timeout polling completion, status=%h", status_out);
                    $fatal(1);
                end
            end
        end
    endtask

    reg          sa_start = 1'b0;
    reg  [31:0]  sa_base  = 32'd0, sa_len = 32'd0;
    wire         sa_busy, sa_done, sa_fault, sa_arvalid;

    kv_hp_reader u_standalone_check (
        .clk           (clk),
        .resetn        (resetn),
        .start         (sa_start),
        .base_addr     (sa_base),
        .length_bytes  (sa_len),
        .busy          (sa_busy),
        .done          (sa_done),
        .fault         (sa_fault),
        .stream_valid  (),
        .stream_data   (),
        .stream_ready  (1'b1),
        .m_axi_araddr  (),
        .m_axi_arlen   (),
        .m_axi_arsize  (),
        .m_axi_arburst (),
        .m_axi_arvalid (sa_arvalid),
        .m_axi_arready (1'b1),
        .m_axi_rdata   (128'd0),
        .m_axi_rresp   (2'b00),
        .m_axi_rlast   (1'b0),
        .m_axi_rvalid  (1'b0),
        .m_axi_rready  ()
    );

    reg [1023:0] vectors_path;
    integer fd, scanned, vec_count;
    reg [255:0] case_name;
    reg [31:0] mode, b0, l0, b1, l1, seed;
    reg [31:0] exp_bytes0, exp_beats0, exp_bursts0, exp_chk0;
    reg [31:0] exp_bytes1, exp_beats1, exp_bursts1, exp_chk1;
    reg [31:0] rval, status, got_cycles, got_b0, got_b1, got_c0, got_c1, got_bt0, got_bt1;

    initial begin
        if (!$value$plusargs("vectors=%s", vectors_path)) begin
            $display("FAIL: Supply +vectors=<path>");
            $fatal(1);
        end

        repeat (4) @(posedge clk);
        resetn <= 1'b1;
        repeat (2) @(posedge clk);

        // 1. Check Core ID ('KHB1') and Features + standalone kv_hp_reader invalid-start rejection
        @(posedge clk);
        sa_base  <= 32'h8000_0000; // Outside DDR_LOW
        sa_len   <= 32'h0000_0100;
        sa_start <= 1'b1;
        @(posedge clk);
        sa_start <= 1'b0;
        while (!sa_done) begin
            if (sa_arvalid) begin
                $display("FAIL: Standalone kv_hp_reader issued AR on invalid DDR_HIGH address");
                $fatal(1);
            end
            @(posedge clk);
        end
        if (!sa_fault || sa_busy) begin
            $display("FAIL: Standalone kv_hp_reader did not report fault=1 busy=0 on done");
            $fatal(1);
        end

        csr_read(6'h04, rval);
        if (rval !== 32'h4b48_4231) begin
            $display("FAIL: Bad ID %h", rval);
            $fatal(1);
        end
        csr_read(6'h30, rval);
        if (rval !== 32'h0000_0003) begin
            $display("FAIL: Bad FEATURES %h", rval);
            $fatal(1);
        end

        // 2. Negative CSR validation checks (zero, misaligned, DDR_HIGH, 32-bit wrap, bad mode, partial strobe)
        csr_write_ok(6'h08, 32'd0);
        csr_write_ok(6'h0c, 32'h0000_1000);
        csr_write_ok(6'h10, 32'h0000_0000);
        csr_write_err(6'h00, 32'd1, 4'hf); // zero length

        csr_write_ok(6'h0c, 32'h0000_1004);
        csr_write_ok(6'h10, 32'h0000_0100);
        csr_write_err(6'h00, 32'd1, 4'hf); // misaligned base

        csr_write_ok(6'h0c, 32'h8000_0000);
        csr_write_err(6'h00, 32'd1, 4'hf); // DDR_HIGH

        csr_write_ok(6'h0c, 32'h7fff_ff80);
        csr_write_ok(6'h10, 32'h0000_0100);
        csr_write_err(6'h00, 32'd1, 4'hf); // overflows 0x8000_0000

        csr_write_err(6'h08, 32'h0000_0004, 4'hf); // unsupported mode bit
        csr_write_err(6'h0c, 32'h0000_1000, 4'h3); // partial strobe
        if (ar_cnt0 != 0 || ar_cnt1 != 0) begin
            $display("FAIL: Rejected commands issued AR requests");
            $fatal(1);
        end

        // 3. Replay all Python-generated golden vectors
        fd = $fopen(vectors_path, "r");
        if (fd == 0) begin
            $display("FAIL: Could not open %0s", vectors_path);
            $fatal(1);
        end
        vec_count = 0;
        while (!$feof(fd)) begin
            scanned = $fscanf(fd, "%s %x %x %x %x %x %x %x %x %x %x %x %x %x %x\n",
                              case_name, mode, b0, l0, b1, l1, seed,
                              exp_bytes0, exp_beats0, exp_bursts0, exp_chk0,
                              exp_bytes1, exp_beats1, exp_bursts1, exp_chk1);
            if (scanned == 15) begin
                @(posedge clk);
                fault_mode0     <= 2'd0;
                fault_mode1     <= 2'd0;
                stall_seed      <= seed;
                sb_enable       <= mode[1];
                sb_addr0        <= b0;
                sb_addr1        <= b1;
                sb_lfsr         <= (seed == 32'd0) ? 32'h1 : seed;
                clear_mem_stats <= 1'b1;
                @(posedge clk);
                clear_mem_stats <= 1'b0;
                @(posedge clk);

                csr_write_ok(6'h08, mode);
                csr_write_ok(6'h0c, b0);
                csr_write_ok(6'h10, l0);
                csr_write_ok(6'h14, b1);
                csr_write_ok(6'h18, l1);
                csr_write_ok(6'h00, 32'd1);

                poll_completion(status);
                sb_enable <= 1'b0;
                if (status !== 32'h0000_0002) begin
                    $display("FAIL [%0s]: Expected done=1 fault=0 busy=0, got %h", case_name, status);
                    $fatal(1);
                end

                csr_read(6'h1c, got_cycles);
                csr_read(6'h20, got_b0);
                csr_read(6'h24, got_b1);
                csr_read(6'h28, got_c0);
                csr_read(6'h2c, got_c1);
                csr_read(6'h34, got_bt0);
                csr_read(6'h38, got_bt1);

                if (got_b0 !== exp_bytes0 || got_bt0 !== exp_beats0 || ar_cnt0 !== exp_bursts0 || got_c0 !== exp_chk0) begin
                    $display("FAIL [%0s HP0]: bytes=%h/%h beats=%h/%h bursts=%0d/%0d chk=%h/%h",
                             case_name, got_b0, exp_bytes0, got_bt0, exp_beats0, ar_cnt0, exp_bursts0, got_c0, exp_chk0);
                    $fatal(1);
                end
                if (got_b1 !== exp_bytes1 || got_bt1 !== exp_beats1 || ar_cnt1 !== exp_bursts1 || got_c1 !== exp_chk1) begin
                    $display("FAIL [%0s HP1]: bytes=%h/%h beats=%h/%h bursts=%0d/%0d chk=%h/%h",
                             case_name, got_b1, exp_bytes1, got_bt1, exp_beats1, ar_cnt1, exp_bursts1, got_c1, exp_chk1);
                    $fatal(1);
                end
                if (mode[1] && (sb_beats0 !== exp_beats0 || (mode[0] && sb_beats1 !== exp_beats1))) begin
                    $display("FAIL [%0s]: Stream scoreboard beat count mismatch %0d/%0d, %0d/%0d",
                             case_name, sb_beats0, exp_beats0, sb_beats1, exp_beats1);
                    $fatal(1);
                end
                $display("PASS [%0s]: cycles=%0d HP0=%0dB(%0d bursts, xor=%08x) HP1=%0dB(%0d bursts, xor=%08x)",
                         case_name, got_cycles, got_b0, ar_cnt0, got_c0, got_b1, ar_cnt1, got_c1);
                vec_count = vec_count + 1;
            end
        end
        $fclose(fd);

        // 4. Fault injection tests (RRESP=SLVERR, early RLAST, late RLAST) with multiple outstanding bursts
        begin : fault_tests
            integer fmode;
            for (fmode = 1; fmode <= 3; fmode = fmode + 1) begin
                @(posedge clk);
                fault_mode0     <= fmode[1:0];
                fault_idx0      <= 16'd1; // Fault on 2nd burst while later bursts are pipelined
                fault_mode1     <= 2'd0;
                stall_seed      <= 32'h7777_0000 + fmode;
                sb_enable       <= 1'b0;
                clear_mem_stats <= 1'b1;
                @(posedge clk);
                clear_mem_stats <= 1'b0;
                @(posedge clk);

                csr_write_ok(6'h08, 32'd1); // Dual-port mode
                csr_write_ok(6'h0c, 32'h0040_0000);
                csr_write_ok(6'h10, 32'h0000_1000); // 16 bursts
                csr_write_ok(6'h14, 32'h0050_0000);
                csr_write_ok(6'h18, 32'h0000_1000);
                csr_write_ok(6'h00, 32'd1);

                poll_completion(status);
                if (status !== 32'h0000_0006) begin // fault=1, done=1, busy=0
                    $display("FAIL [fault_mode=%0d]: Expected status 0x6, got %h", fmode, status);
                    $fatal(1);
                end
                $display("PASS [fault_mode=%0d]: Cleanly drained in-flight bursts and reported fault=1", fmode);
            end
        end

        // 5. Mid-transfer synchronous resetn assertion & clean post-reset recovery
        @(posedge clk);
        fault_mode0     <= 2'd0;
        fault_mode1     <= 2'd0;
        stall_seed      <= 32'h1234_5678;
        clear_mem_stats <= 1'b1;
        @(posedge clk);
        clear_mem_stats <= 1'b0;
        @(posedge clk);
        csr_write_ok(6'h08, 32'd1);
        csr_write_ok(6'h0c, 32'h0060_0000);
        csr_write_ok(6'h10, 32'h0000_2000);
        csr_write_ok(6'h14, 32'h0070_0000);
        csr_write_ok(6'h18, 32'h0000_2000);
        csr_write_ok(6'h00, 32'd1);
        repeat (40) @(posedge clk);
        resetn <= 1'b0;
        repeat (4) @(posedge clk);
        resetn <= 1'b1;
        repeat (2) @(posedge clk);

        // Verify clean run immediately after reset
        stall_seed <= 32'd0;
        csr_write_ok(6'h08, 32'd0);
        csr_write_ok(6'h0c, 32'h0080_0000);
        csr_write_ok(6'h10, 32'h0000_0400);
        csr_write_ok(6'h00, 32'd1);
        poll_completion(status);
        if (status !== 32'h0000_0002) begin
            $display("FAIL: Post-reset run failed with status=%h", status);
            $fatal(1);
        end
        $display("PASS [post_reset_recovery]: Verified %0d golden vector suites, 3 fault modes, and mid-burst reset", vec_count);
        $finish;
    end
endmodule

`default_nettype wire
