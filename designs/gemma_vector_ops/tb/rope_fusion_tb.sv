// RoPE contraction stress. BASE=1 runs the pre-change engine, which must be
// candidate 0; BASE=0 runs the current engine, which must be candidate 1.
`timescale 1ns/1ps
module rope_fusion_tb #(parameter BASE=0);
    `include "counts.vh"
    localparam TOTAL=ROPE_COMMANDS*256;
    reg [95:0] stimulus[0:TOTAL-1];
    reg [159:0] expected[0:TOTAL-1];
    reg [3:0] tags[0:TOTAL-1];
    reg clk=0, rst_n=0, cmd_valid=0, in_valid=0, out_ready=0;
    reg [31:0] in_x, in_a, in_b;
    wire cmd_ready, in_ready, out_valid, done, error;
    wire [31:0] out_data;
    always #5 clk=~clk;
    generate if (BASE) begin : g
        gemma_vector_ops_base dut(clk,rst_n,cmd_valid,cmd_ready,3'd1,10'd256,in_valid,in_ready,
            in_x,in_a,in_b,out_valid,out_ready,out_data,done,error);
    end else begin : g
        gemma_vector_ops dut(clk,rst_n,cmd_valid,cmd_ready,3'd1,10'd256,in_valid,in_ready,
            in_x,in_a,in_b,out_valid,out_ready,out_data,done,error);
    end endgenerate

    integer mismatch[0:3][0:4], outputs[0:3];
    integer command, sent, received, k, t, cycles, stalled, failures;
    reg [31:0] random;
    wire [31:0] want[0:4];
    genvar c;
    generate for (c=0;c<5;c=c+1) begin : w
        assign want[c]=expected[command*256+received][159-32*c -: 32];
    end endgenerate
    always @(posedge clk) if (rst_n) cycles<=cycles+1;
    always @(posedge clk) if (out_valid && out_ready) begin
        t=tags[command*256+received];
        outputs[t]=outputs[t]+1;
        for (k=0;k<5;k=k+1) if (out_data!==want[k]) mismatch[t][k]=mismatch[t][k]+1;
        received=received+1;
    end
    // Held output must stay stable under backpressure.
    reg held; reg [31:0] held_data;
    always @(posedge clk) begin
        if (held && (!out_valid || out_data!==held_data)) begin
            $display("FAIL output changed while stalled"); failures=failures+1;
        end
        held<=out_valid && !out_ready; held_data<=out_data;
    end

    initial begin
        $readmemh("rope_in.hex",stimulus);
        $readmemh("rope_expected.hex",expected);
        $readmemh("rope_tag.hex",tags);
        for (t=0;t<4;t=t+1) begin outputs[t]=0; for (k=0;k<5;k=k+1) mismatch[t][k]=0; end
        cycles=0; failures=0; held=0; random=32'h1badf00d; command=0; received=0;
        repeat (3) @(negedge clk);
        rst_n=1;
        for (command=0;command<ROPE_COMMANDS;command=command+1) begin
            stalled=command[0];                     // odd commands: two-sided random stalls
            received=0;
            @(negedge clk); cmd_valid=1;
            while (!cmd_ready) @(negedge clk);
            @(negedge clk); cmd_valid=0;
            sent=0;
            while (sent<256) begin
                random=random*32'd1664525+32'd1013904223;
                in_valid=!stalled || random[30:29]!=0;
                {in_x,in_a,in_b}=stimulus[command*256+sent];
                if (!in_valid) {in_x,in_a,in_b}={3{random}};
                @(posedge clk); if (in_valid && in_ready) sent=sent+1;
                @(negedge clk);
            end
            in_valid=0;
            while (!done) begin
                random=random*32'd1664525+32'd1013904223;
                out_ready=!stalled || random[30:28]>2;
                @(negedge clk);
            end
            out_ready=0;
            if (received!=256 || error) begin
                $display("FAIL command %0d delivered %0d error %0d",command,received,error);
                failures=failures+1;
            end
        end
        for (t=0;t<4;t=t+1)
            $display("rtl base=%0d tag=%0d outputs=%0d mismatches c0=%0d c1=%0d c2=%0d c3=%0d c4=%0d",
                BASE,t,outputs[t],mismatch[t][0],mismatch[t][1],mismatch[t][2],mismatch[t][3],mismatch[t][4]);
        $display("rtl base=%0d clocks=%0d for %0d RoPE commands",BASE,cycles,ROPE_COMMANDS);
        for (t=0;t<4;t=t+1) for (k=0;k<5;k=k+1)
            if ((mismatch[t][k]==0) != (k==(BASE?0:1))) failures=failures+1;
        if (failures) $display("FAIL base=%0d failures=%0d",BASE,failures);
        else $display("PASS base=%0d: only candidate %0d matches in every class",BASE,BASE?0:1);
        $finish;
    end
endmodule
