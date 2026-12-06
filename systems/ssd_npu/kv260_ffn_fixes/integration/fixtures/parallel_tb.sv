`timescale 1ns/1ps
module projection_lane_source #(parameter ID=0) (
    input wire clk, start, input wire ready, input wire m_valid, input wire [31:0] m_index,
    input wire signed [63:0] m_value,
    input wire done,
    output reg valid=0, output reg [127:0] data=0, output reg [31:0] rows, base,
    output integer accepted_count, output integer output_count
);
    reg [127:0] beats[0:175000];
    integer nbeats, cycles, stall, seed, output_fd, first_cycle, last_cycle;
    reg accepted;
    string prefix;
    initial begin
        if (!$value$plusargs("PREFIX=%s",prefix) || !$value$plusargs("SHARD=%d",rows)
            || !$value$plusargs("STALL=%d",stall)) $fatal(1,"arguments");
        base=37+ID*rows;
        nbeats=43+(rows*680+15)/16;
        $readmemh($sformatf("%s.%0d.hex",prefix,ID),beats,0,nbeats-1);
        output_fd=$fopen($sformatf("%s.%0d.csv",prefix,ID),"w");
        if (!output_fd) $fatal(1,"open");
        accepted_count=0; output_count=0; cycles=0; first_cycle=-1; last_cycle=-1;
        seed=246353424+7919*ID; accepted=0;
        @(posedge start); @(posedge clk); #1;
        while (!done) begin
            @(negedge clk);
            seed=seed^(seed<<13); seed=seed^($unsigned(seed)>>17); seed=seed^(seed<<5);
            if (!valid || accepted) valid=accepted_count<nbeats && (!stall || (seed & 3)!=0);
            data=accepted_count<nbeats ? beats[accepted_count] : 0;
            @(posedge clk);
            accepted=valid && ready;
            if (m_valid) begin
                if (m_index !== base+output_count) $fatal(1,"row order");
                $fdisplay(output_fd,"%0d,%0d,%0d",m_index,m_value,cycles+1);
                if (!output_count) first_cycle=cycles+1;
                last_cycle=cycles+1;
                output_count=output_count+1;
            end
            #1;
            if (accepted) accepted_count=accepted_count+1;
            cycles=cycles+1;
        end
        $fclose(output_fd);
        $display("lane=%0d rows=%0d beats=%0d first=%0d last=%0d",ID,output_count,accepted_count,first_cycle,last_cycle);
    end
endmodule

module parallel_tb #(parameter LANES=1);
    reg clk=0,resetn=0,start=0;
    always #5 clk=~clk;
    wire [LANES-1:0] s_valid,s_ready,m_valid;
    wire [LANES*128-1:0] s_data;
    wire [LANES*32-1:0] lane_rows,lane_base,m_index,rows_done,beats_in;
    wire [LANES*64-1:0] m_value;
    wire [LANES*2-1:0] flags;
    wire busy,done;
    projections_parallel #(.LANES(LANES)) dut(.*);
    genvar j;
    generate for (j=0;j<LANES;j=j+1) begin: gen
        wire [31:0] n_inputs,n_outputs;
        projection_lane_source #(.ID(j)) source(.clk(clk),.start(start),.ready(s_ready[j]),
            .valid(s_valid[j]),.data(s_data[j*128+:128]),.done(done),
            .m_valid(m_valid[j]),.m_index(m_index[32*j+:32]),.m_value(m_value[64*j+:64]),
            .rows(lane_rows[32*j+:32]),.base(lane_base[32*j+:32]),
            .accepted_count(n_inputs),.output_count(n_outputs));
        always @(negedge clk) if(done && (rows_done[32*j+:32]!==n_outputs ||
            lane_rows[32*j+:32]!==n_outputs || beats_in[32*j+:32]!==n_inputs ||
            n_inputs!==43+(n_outputs*680+15)/16)) $fatal(1,"final lane counters");
    end endgenerate
    integer cycles, simultaneous, concurrency, i;
    initial begin
        repeat(3) @(negedge clk);
        if ({busy,done} !== 0) $fatal(1,"reset");
        resetn=1; start=1;
        @(posedge clk); #1;
        if (busy!==1) $fatal(1,"launch");
        start=0; cycles=0; simultaneous=0;
        while (!done) begin
            @(posedge clk);
            concurrency=0;
            for (i=0;i<LANES;i=i+1) if(m_valid[i]) concurrency=concurrency+1;
            if (concurrency>simultaneous) simultaneous=concurrency;
            #1; cycles=cycles+1;
            if (!busy || cycles>400000) $fatal(1,"busy/timeout");
        end
        if(flags !== 0) $fatal(1,"arithmetic flags");
        @(posedge clk); #1;
        if ({busy,done} !== 0) $fatal(1,"completion pulse");
        $display("PASS lanes=%0d cycles=%0d peak_concurrent_results=%0d",LANES,cycles,simultaneous);
        $finish;
    end
endmodule
