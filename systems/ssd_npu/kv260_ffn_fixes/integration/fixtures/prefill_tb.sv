`timescale 1ns/1ps
module prefill_tb #(parameter LANES=1, MAX_BATCH=8);
    reg clk=0, resetn=0, start=0, s_valid=0;
    always #5 clk=~clk;
    reg [5:0] batch_len;
    reg [31:0] rows, row_base=37;
    reg [127:0] s_data=0;
    wire s_ready, busy, done, err_cfg;
    wire [LANES-1:0] m_valid;
    wire [LANES*32-1:0] m_row_index;
    wire [LANES*6-1:0] m_tok_index;
    wire [LANES*64-1:0] m_value;
    wire [1:0] flags;
    wire [31:0] rows_done, outputs_emitted, beats_in, act_beats_in, weight_beats_in;
    wire [31:0] busy_cycles, stall_source_cycles, stall_wbuf_backpressure_cycles, compute_active_cycles;
    prefill_ws_proj #(.MAX_BATCH(MAX_BATCH), .TOK_LANES(LANES)) dut(.*);

    reg [127:0] mem[0:176000];
    integer cfg_batch, beat_count, read_pos, cycle, stall, seed, fd, lane, committed;
    string infile, outfile;
    reg accepted=0;
    initial begin
        if (!$value$plusargs("IN=%s", infile) || !$value$plusargs("OUT=%s", outfile)
            || !$value$plusargs("BATCH=%d", cfg_batch) || !$value$plusargs("ROWS=%d", rows)
            || !$value$plusargs("STALL=%d", stall)) $fatal(1, "missing arguments");
        if (cfg_batch < 1 || cfg_batch > MAX_BATCH) $fatal(1, "unsupported bench batch");
        batch_len=cfg_batch[5:0];
        beat_count=43*cfg_batch+(rows*680+15)/16;
        $readmemh(infile, mem, 0, beat_count-1);
        fd=$fopen(outfile, "w");
        if (!fd) $fatal(1, "opening trace");

        repeat(3) @(negedge clk);
        if ({busy,done,m_valid} !== 0) $fatal(1, "reset");
        resetn=1;
        start=1;
        @(posedge clk);
        #1;
        if (!busy || err_cfg) $fatal(1, "launch");
        start=0;
        seed=246353424;
        cycle=0;
        read_pos=0;
        committed=0;

        while (!done) begin
            @(negedge clk);
            seed=seed^(seed<<13);
            seed=seed^($unsigned(seed)>>17);
            seed=seed^(seed<<5);
            if (!s_valid || accepted)
                s_valid=read_pos<beat_count && (!stall || (seed&3)!=0);
            s_data=read_pos<beat_count ? mem[read_pos] : 0;
            @(posedge clk);
            accepted=s_valid && s_ready;
            for (lane=0; lane<LANES; lane=lane+1) begin
                if (m_valid[lane]) begin
                    $fdisplay(fd,"%0d,%0d,%0d,%0d,%0d", m_row_index[lane*32+:32],
                              m_tok_index[lane*6+:6], $signed(m_value[lane*64+:64]), cycle+1, lane);
                    committed=committed+1;
                end
            end
            #1;
            if (accepted) read_pos=read_pos+1;
            cycle=cycle+1;
            if (cycle > 4000000) $fatal(1, "completion timeout");
        end

        if (err_cfg || flags !== 0 || read_pos != beat_count || beats_in !== beat_count
            || act_beats_in !== 43*cfg_batch || weight_beats_in !== beat_count-43*cfg_batch
            || rows_done !== rows || outputs_emitted !== rows*cfg_batch || committed != rows*cfg_batch
            || m_valid !== 0) $fatal(1, "completion counts or flags");
        $display("PASS cycles=%0d hardware_cycles=%0d beats=%0d weight_beats=%0d act_beats=%0d outputs=%0d source_stall=%0d weight_buffer_stall=%0d compute_active=%0d",
                 cycle, busy_cycles, beats_in, weight_beats_in, act_beats_in, outputs_emitted,
                 stall_source_cycles, stall_wbuf_backpressure_cycles, compute_active_cycles);
        @(posedge clk);
        #1;
        if (done !== 0 || m_valid !== 0) $fatal(1, "completion is a single idle pulse");
        $fclose(fd);
        $finish;
    end
endmodule
