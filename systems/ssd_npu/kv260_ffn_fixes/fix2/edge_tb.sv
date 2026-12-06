`timescale 1ns/1ps
module edge_tb;
    reg clk=0,resetn=0,start=0,s_valid=0;
    reg [31:0] rows=0,row_base=0;
    reg [127:0] s_data=0;
    wire s_ready, busy,done,m_valid;
    wire [31:0] m_index,rows_done,beats_in;
    wire signed [63:0] m_value;
    wire [1:0] flags;
    wire rready,rbusy,rdone,rvalid;
    wire [31:0] rindex,rrows,rbeats;
    wire signed [63:0] rvalue;
    wire [1:0] rflags;
    projections dut(.*);
    baseline_projection ref_dut(.s_ready(rready),.busy(rbusy),.done(rdone),.m_valid(rvalid),
        .m_index(rindex),.rows_done(rrows),.beats_in(rbeats),.m_value(rvalue),.flags(rflags),.*);
    always #5 clk=~clk;

    reg [127:0] mem[0:999];
    reg [63:0] expected[0:19];
    integer nbeats,nrows,flagval,abort_at,cycles,commits,ncmd,seed;
    string infile,goldfile;

    task automatic compare_outputs;
        begin
            if ({s_ready,busy,done,m_valid,rows_done,beats_in,flags} !==
                {rready,rbusy,rdone,rvalid,rrows,rbeats,rflags}) $fatal(1,"control differs");
            if(m_valid && {m_index,m_value} !== {rindex,rvalue}) $fatal(1,"data differs");
        end
    endtask

    task automatic command(input integer abort_beat);
        integer idx,got;
        reg accepted;
        begin
            @(negedge clk); rows=nrows; row_base=32'hfffffff8+ncmd; resetn=1; start=1; s_valid=0;
            @(posedge clk); #1; compare_outputs();
            if (!busy || flags!=0 || beats_in!=0 || rows_done!=0) $fatal(1,"bad restart");
            @(negedge clk); start=0;
            idx=0; got=0; cycles=0; accepted=0;
            while (!done && (abort_beat<0 || idx!=abort_beat)) begin
                seed=seed^(seed<<13); seed=seed^($unsigned(seed)>>17); seed=seed^(seed<<5);
                if (!s_valid || accepted) s_valid=(idx<nbeats && (seed&7)!=0);
                s_data=idx<nbeats ? mem[idx] : 128'hbad;
                @(posedge clk);
                compare_outputs();
                accepted=s_valid && s_ready;
                if(m_valid) begin
                    if(m_index !== row_base+got) $fatal(1,"index");
                    if(flagval==0 && m_value !== expected[got]) $fatal(1,"fixed oracle");
                    got=got+1;
                end
                if(accepted) idx=idx+1;
                #1; compare_outputs(); cycles=cycles+1;
                if(cycles>nbeats*5+100) $fatal(1,"timeout");
                @(negedge clk);
            end
            s_valid=0;
            if (abort_beat>=0) begin
                resetn=0;
                @(posedge clk); #1;
                compare_outputs();
                if ({busy,done,m_valid,rows_done,beats_in,flags}!==0) $fatal(1,"reset");
            end else begin
                if (!done || idx!=nbeats || got!=nrows || beats_in!==nbeats ||
                    rows_done!==nrows || flags!==flagval[1:0]) $fatal(1,"counts or flag %b expected %d",flags,flagval);
                commits=commits+got;
            end
            ncmd=ncmd+1;
        end
    endtask
    initial begin
        if(!$value$plusargs("IN=%s",infile)||!$value$plusargs("GOLD=%s",goldfile)
          ||!$value$plusargs("ROWS=%d",nrows)||!$value$plusargs("FLAGS=%d",flagval)
          ||!$value$plusargs("ABORT=%d",abort_at)) $fatal(1,"args");
        nbeats=43+(nrows*680+15)/16;
        $readmemh(infile,mem,0,nbeats-1);
        if(nrows>0 && flagval==0) $readmemh(goldfile,expected,0,nrows-1);
        seed=63957; commits=0; ncmd=0;
        repeat(3) @(posedge clk);
        if(abort_at>=0) command(abort_at);
        command(-1); command(-1);
        $display("PASS rows=%0d flags=%0d abort_after_beats=%0d completed=%0d",nrows,flagval,abort_at,commits);
        $finish;
    end
endmodule
