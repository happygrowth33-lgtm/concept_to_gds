`timescale 1ns/1ps
// Byte-accurate bench. Subordinate modes:
//   0 always ready          1 AWREADY only in a cycle where WVALID is high (W-first subordinate)
//   2 WREADY only after AW  3 independent random stalls on AW, W and B
//   4 all W beats accepted before AW (AWREADY held low until WLAST has been taken)
// +define+V1 runs revision 1 (no strobes) in the same bench.
module tb;
    reg clk = 0, reset = 1; always #4 clk = ~clk;
    integer mode, seed, seed0, nwrites, errs = 0, bursts = 0, beats = 0, max_len = 0, pcross = 0, wfirst = 0, berrs = 0, stuck = 0;
    reg wr_valid = 0, drain = 0, error_clear = 0;
    reg [31:0] wr_addr; reg [127:0] wr_data; reg [15:0] wr_strb;
    reg [23:0] probe_tag = 0;
    wire wr_ready, empty, probe_block, error;
    wire awvalid, wvalid, wlast, bready; reg awready = 0, wready = 0, bvalid = 0; reg [1:0] bresp = 0;
    wire [31:0] awaddr; wire [7:0] awlen; wire [127:0] wdata; wire [15:0] wstrb;
`ifdef V1
    assign wstrb = 16'hffff;
    gemma_write_coalescer dut(.clk(clk), .reset(reset), .wr_valid(wr_valid), .wr_ready(wr_ready), .wr_addr(wr_addr),
        .wr_data(wr_data), .drain(drain), .empty(empty), .probe_tag(probe_tag), .probe_block(probe_block),
        .error(error), .error_clear(error_clear), .m_axi_awvalid(awvalid), .m_axi_awready(awready),
        .m_axi_awaddr(awaddr), .m_axi_awlen(awlen), .m_axi_wvalid(wvalid), .m_axi_wready(wready),
        .m_axi_wdata(wdata), .m_axi_wlast(wlast), .m_axi_bvalid(bvalid), .m_axi_bready(bready), .m_axi_bresp(bresp));
`else
    gemma_write_coalescer2 dut(.clk(clk), .reset(reset), .wr_valid(wr_valid), .wr_ready(wr_ready), .wr_addr(wr_addr),
        .wr_data(wr_data), .wr_strb(wr_strb), .drain(drain), .empty(empty), .probe_tag(probe_tag),
        .probe_block(probe_block), .error(error), .error_clear(error_clear), .m_axi_awvalid(awvalid),
        .m_axi_awready(awready), .m_axi_awaddr(awaddr), .m_axi_awlen(awlen), .m_axi_wvalid(wvalid),
        .m_axi_wready(wready), .m_axi_wdata(wdata), .m_axi_wstrb(wstrb), .m_axi_wlast(wlast),
        .m_axi_bvalid(bvalid), .m_axi_bready(bready), .m_axi_bresp(bresp));
`endif
    // 64 KiB of memory at 0x10000000, reference and subordinate copies
    reg [7:0] ref_mem [0:65535], sub_mem [0:65535];
    integer i;
    // ---- subordinate
    reg s_aw = 0, s_last = 0; reg [31:0] s_addr; reg [7:0] s_len; integer s_beats = 0;
    reg [127:0] q_data [0:255]; reg [15:0] q_strb [0:255]; integer k;
    reg inject_err = 0, s_err = 0;
    always @(*) begin
        case (mode)
        0: begin awready = !s_aw; wready = !s_last; end
        1: begin awready = !s_aw && wvalid; wready = !s_last; end
        2: begin awready = !s_aw; wready = !s_last && s_aw; end
        4: begin awready = !s_aw && s_last; wready = !s_last; end
        default: begin awready = !s_aw && r_aw; wready = !s_last && r_w; end
        endcase
    end
    reg r_aw = 0, r_w = 0, r_b = 0;
    always @(negedge clk) begin r_aw = ($random(seed) & 3) == 0; r_w = ($random(seed) & 3) != 0; r_b = ($random(seed) & 3) == 0; end
    always @(posedge clk) if (!reset) begin
        if (awvalid && awready) begin
            s_aw <= 1; s_addr <= awaddr; s_len <= awlen; bursts = bursts + 1;
            if (s_beats != 0 || (wvalid && wready)) begin end
            if ({20'd0, awaddr[11:0]} + (awlen + 1) * 16 > 4096) pcross = pcross + 1;
            if (awlen + 1 > max_len) max_len = awlen + 1;
            if (s_beats > 0) wfirst = wfirst + 1;
        end
        if (wvalid && wready) begin
            q_data[s_beats] = wdata; q_strb[s_beats] = wstrb; s_beats = s_beats + 1; beats = beats + 1;
            if (wlast) s_last <= 1;
        end
        if (s_aw && s_last && !bvalid && (mode != 3 || r_b)) begin
            // commit the burst (an erroring burst is not committed, and the reference drops it too)
            if (s_beats != s_len + 1) begin errs = errs + 1; $display("FRAME beats %0d len %0d", s_beats, s_len); end
            s_err = inject_err;
            for (k = 0; k < s_beats; k = k + 1)
                for (i = 0; i < 16; i = i + 1)
                    if (q_strb[k][i] && !s_err) sub_mem[(s_addr[15:0] + 16*k + i) & 16'hffff] = q_data[k][8*i +: 8];
            bvalid <= 1; bresp <= s_err ? 2'b10 : 2'b00; if (s_err) berrs = berrs + 1;
        end
        if (bvalid && bready) begin bvalid <= 0; s_aw <= 0; s_last <= 0; s_beats = 0; end
    end
    // ---- stimulus
    task write(input [31:0] a, input [127:0] d, input [15:0] s_in);
        reg [15:0] s;
        integer guard;
        begin
            s = s_in;
`ifdef V1
            s = 16'hffff;                      // revision 1 has no strobes
`endif
            wr_addr = a; wr_data = d; wr_strb = s; wr_valid = 1; guard = 0;
            @(posedge clk);
            while (!wr_ready) begin
                guard = guard + 1;
                if (guard > 3000) begin stuck = 1; $display("STUCK waiting for wr_ready"); report; $finish; end
                @(posedge clk);
            end
            #1 wr_valid = 0;
            for (i = 0; i < 16; i = i + 1) if (s[i] && !inject_err) ref_mem[(a[15:0] + i) & 16'hffff] = d[8*i +: 8];
        end
    endtask
    task flush;
        integer guard;
        begin
            drain = 1; guard = 0;
            @(posedge clk);
            while (!empty) begin
                guard = guard + 1;
                if (guard > 3000) begin stuck = 1; $display("STUCK waiting for empty"); report; $finish; end
                @(posedge clk);
            end
            #1 drain = 0;
        end
    endtask
    task report;
        begin
            for (i = 0; i < 65536; i = i + 1) if (ref_mem[i] !== sub_mem[i]) errs = errs + 1;
            $display("RESULT mode=%0d seed=%0d writes=%0d bursts=%0d beats=%0d max_burst=%0d w_before_aw_bursts=%0d page_cross=%0d bresp_errors=%0d sticky_error=%0d byte_mismatch_or_frame=%0d stuck=%0d",
                     mode, seed0, nwrites, bursts, beats, max_len, wfirst, pcross, berrs, error, errs, stuck);
        end
    endtask
    reg [31:0] a; integer n, run, r;
    reg [15:0] strb;
    initial begin
        if (!$value$plusargs("mode=%d", mode)) mode = 0;
        if (!$value$plusargs("seed=%d", seed)) seed = 1;
        seed0 = seed;
        for (i = 0; i < 65536; i = i + 1) begin ref_mem[i] = i[7:0] ^ 8'h5a; sub_mem[i] = i[7:0] ^ 8'h5a; end
        repeat (4) @(posedge clk); #1 reset = 0;
        nwrites = 0;
        // directed: runs ending exactly at, and starting just before, a 4 KiB boundary
        a = 32'h10000f00; for (n = 0; n < 20; n = n + 1) begin write(a + 16*n, {4{32'hc0de0000 + n}}, 16'hffff); nwrites = nwrites + 1; end
        a = 32'h10001fe0; for (n = 0; n < 6; n = n + 1) begin write(a + 16*n, {4{32'hb0b00000 + n}}, 16'h0ff0); nwrites = nwrites + 1; end
        flush;
        // directed: failing burst reported, then cleared
`ifndef V1
        inject_err = 1; for (n = 0; n < 3; n = n + 1) begin write(32'h10003000 + 16*n, {4{32'hdead0000 + n}}, 16'hffff); nwrites = nwrites + 1; end
        flush; inject_err = 0;
        if (!error) begin errs = errs + 1; $display("ERROR not reported"); end
        error_clear = 1; @(posedge clk); #1 error_clear = 0;
        if (error) begin errs = errs + 1; $display("ERROR not cleared"); end
`endif
        // random: runs of random length, random strobes, rewrites of the same address, random idle and drains
        for (run = 0; run < 400; run = run + 1) begin
            a = 32'h10000000 + (($random(seed) & 16'h0fff) << 4);
            r = 1 + ($random(seed) & 31);
            for (n = 0; n < r; n = n + 1) begin
`ifdef V1
                strb = 16'hffff;
`else
                strb = ($random(seed) & 3) == 0 ? $random(seed) : 16'hffff;
`endif
                if (($random(seed) & 15) == 0) a = a - 16;            // rewrite the previous address
                write(a, {$random(seed), $random(seed), $random(seed), $random(seed)}, strb);
                nwrites = nwrites + 1; a = a + 16;
                if (($random(seed) & 7) == 0) repeat ($random(seed) & 3) @(posedge clk);
            end
            if (($random(seed) & 3) == 0) flush;
        end
        flush;
        report; $finish;
    end
endmodule
