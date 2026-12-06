`timescale 1ns/1ps
module projections_tb;
    reg clk=0, resetn=0, start=0, s_valid=0;
    always #5 clk=~clk;
    reg [31:0] rows=0, row_base=0;
    reg [127:0] s_data=0;
    wire s_ready, busy, done, m_valid;
    wire [31:0] m_index, rows_done, beats_in;
    wire signed [63:0] m_value;
    wire [1:0] flags;
    projections dut(.*);

    reg [127:0] mem[0:175000];
    integer nbeat, index, committed, cycles, first_cycle, last_cycle, stall, seed;
    string infile, outfile;
    integer output_fd;
    reg accepted;
    initial begin
        if (!$value$plusargs("IN=%s",infile) || !$value$plusargs("OUT=%s",outfile)
            || !$value$plusargs("ROWS=%d",rows) || !$value$plusargs("BASE=%d",row_base)
            || !$value$plusargs("STALL=%d",stall)) $fatal(1,"arguments missing");
        nbeat = 43 + (rows * 680 + 15)/16;
        $readmemh(infile, mem, 0, nbeat-1);
        output_fd = $fopen(outfile, "w");
        if (!output_fd) $fatal(1,"open output");
        repeat (3) @(negedge clk);
        if ({done,busy,m_valid} !== 0) $fatal(1,"reset");
        resetn=1;
        start=1;
        @(posedge clk); #1;
        if (busy !== 1) $fatal(1,"start");
        cycles=0; index=0; committed=0; first_cycle=-1; last_cycle=-1;
        seed=246353424;
        while (!done) begin
            @(negedge clk);
            start=0;
            seed = seed ^ (seed << 13); seed = seed ^ ($unsigned(seed) >> 17); seed = seed ^ (seed << 5);
            if (!s_valid || accepted) s_valid = (index<nbeat) && (!stall || (seed & 3)!=0);
            s_data = (index<nbeat) ? mem[index] : 128'hdeadbeef;
            @(posedge clk);
            accepted=s_valid && s_ready;
            if (m_valid) begin
                if (m_index !== row_base+committed) $fatal(1,"row index");
                $fdisplay(output_fd,"%0d,%0d,%0d",m_index,m_value,cycles+1);
                if (!committed) first_cycle=cycles+1;
                last_cycle=cycles+1;
                committed=committed+1;
            end
            #1;
            cycles=cycles+1;
            if (accepted) index=index+1;
            if (cycles>5*nbeat+100) $fatal(1,"timeout");
        end
        if (busy !== 0 || flags !== 0 || index!=nbeat || beats_in!==nbeat ||
            committed!=rows || rows_done!==rows) $fatal(1,"final flags/count");
        @(posedge clk); #1;
        if (done !== 0 || m_valid !== 0) $fatal(1,"completion pulse");
        $fclose(output_fd);
        $display("PASS rows=%0d beats=%0d bytes=%0d cycles=%0d first=%0d last=%0d",rows,beats_in,beats_in*16,cycles,first_cycle,last_cycle);
        $finish;
    end
endmodule
