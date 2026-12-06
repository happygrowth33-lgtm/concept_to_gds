// FFN-FIX1 extra check: several commands back to back on one engine with a
// source that keeps offering the next beats, also while the engine is idle.
`timescale 1ns/1ps
module multi_tb;
    reg clk=0, resetn=0, start=0, s_valid=0;
    always #5 clk=~clk;
    reg [31:0] rows=0, row_base=0;
    reg [127:0] s_data=0;
    wire s_ready, busy, done, m_valid;
    wire [31:0] m_index, rows_done, beats_in;
    wire signed [63:0] m_value;
    wire [1:0] flags;
    projections dut(.*);

    reg [127:0] mem[0:65535];
    reg [31:0] plan[0:255];
    integer ncmd, c, index, expect_beats, committed, cycles, stall, seed, fd, gap, waited, idle_gap;
    string infile, planfile, outfile;
    reg accepted;
    initial begin
        if (!$value$plusargs("IN=%s",infile) || !$value$plusargs("PLAN=%s",planfile) ||
            !$value$plusargs("OUT=%s",outfile) || !$value$plusargs("NCMD=%d",ncmd) ||
            !$value$plusargs("STALL=%d",stall) || !$value$plusargs("GAP=%d",idle_gap)) $fatal(1,"arguments");
        $readmemh(infile, mem);
        $readmemh(planfile, plan);
        fd=$fopen(outfile,"w");
        seed=987654321; index=0; accepted=0;
        repeat (3) @(negedge clk);
        resetn=1;
        for (c=0; c<ncmd; c=c+1) begin
            rows=plan[c]; row_base=1000*c;
            expect_beats = index + 43 + (rows*680+15)/16;
            committed=0; cycles=0;
            // idle cycles with the source already offering data: nothing may be accepted
            for (gap=0; gap<idle_gap; gap=gap+1) begin
                @(negedge clk); s_valid=1; s_data=mem[index];
                @(posedge clk);
                if (s_ready !== 0 || busy !== 0) $fatal(1,"ready or busy while idle");
                #1;
            end
            @(negedge clk); start=1; s_valid=!stall; s_data=mem[index];
            @(posedge clk);
            if (s_valid && s_ready) $fatal(1,"accepted on the launch cycle");
            #1; start=0; accepted=0;
            if (busy !== 1) $fatal(1,"start");
            while (!done) begin
                @(negedge clk);
                seed = seed ^ (seed << 13); seed = seed ^ ($unsigned(seed) >> 17); seed = seed ^ (seed << 5);
                // The source never runs dry: it always has the next command's beats.
                if (!s_valid || accepted) s_valid = !stall || (seed & 3)!=0;
                s_data = mem[index];
                @(posedge clk);
                accepted = s_valid && s_ready;
                if (m_valid) begin
                    if (m_index !== row_base+committed) $fatal(1,"row index");
                    $fdisplay(fd,"%0d,%0d,%0d",c,m_index,m_value);
                    committed=committed+1;
                end
                #1;
                if (accepted) index=index+1;
                cycles=cycles+1;
                if (cycles>200000) $fatal(1,"timeout");
            end
            if (busy !== 0 || flags !== 0 || index != expect_beats ||
                beats_in !== 43 + (rows*680+15)/16 || committed != rows || rows_done !== rows)
                $fatal(1,"command %0d final counts index=%0d expect=%0d beats_in=%0d", c, index, expect_beats, beats_in);
            $display("command=%0d rows=%0d beats=%0d cycles=%0d", c, rows, beats_in, cycles);
        end
        @(posedge clk); #1;
        if (done !== 0 || m_valid !== 0 || s_ready !== 0) $fatal(1,"completion");
        $fclose(fd);
        $display("PASS commands=%0d beats=%0d", ncmd, index);
        $finish;
    end
endmodule
