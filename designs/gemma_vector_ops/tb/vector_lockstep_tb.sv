// Every opcode other than RoPE: the current engine and the pre-change engine
// receive the same stream and must agree on every pin in every clock.
`timescale 1ns/1ps
module vector_lockstep_tb;
    reg clk=0, rst_n=0, cmd_valid=0, in_valid=0, out_ready=0;
    reg [2:0] cmd_op; reg [9:0] cmd_len;
    reg [31:0] in_x, in_a, in_b;
    wire [1:0] cmd_ready, in_ready, out_valid, done, error;
    wire [31:0] out_data[0:1];
    always #5 clk=~clk;
    gemma_vector_ops now(clk,rst_n,cmd_valid,cmd_ready[0],cmd_op,cmd_len,in_valid,in_ready[0],
        in_x,in_a,in_b,out_valid[0],out_ready,out_data[0],done[0],error[0]);
    gemma_vector_ops_base base(clk,rst_n,cmd_valid,cmd_ready[1],cmd_op,cmd_len,in_valid,in_ready[1],
        in_x,in_a,in_b,out_valid[1],out_ready,out_data[1],done[1],error[1]);
    integer failures=0, compared=0, transfers=0, errors=0, i, sent, round;
    reg [31:0] random=32'h5eed1234;
    always @(posedge clk) if (rst_n) begin
        compared=compared+1;
        if (cmd_ready[0]!==cmd_ready[1] || in_ready[0]!==in_ready[1] || out_valid[0]!==out_valid[1] ||
            done[0]!==done[1] || error[0]!==error[1] || ^{cmd_ready,in_ready,out_valid,done,error}===1'bx ||
            (out_valid[0] && (out_data[0]!==out_data[1] || ^out_data[0]===1'bx))) begin
            if (failures<10) $display("FAIL divergence op=%0d at %0t",cmd_op,$time);
            failures=failures+1;
        end
        if (out_valid[0] && out_ready) transfers=transfers+1;
        if (error[0]) errors=errors+1;
    end
    function [31:0] sample(input [31:0] r, input integer kind);
        case (kind)
            0: sample={r[31],8'd120+r[26:23],r[22:0]};            // ordinary magnitudes
            1: sample={r[31],31'b0};                                // signed zeros
            2: sample={r[31],8'd0,r[22:0]};                         // subnormals
            default: sample={r[31],8'd40+r[30:24],r[22:0]};         // wide finite range
        endcase
    endfunction
    task step; begin random=random*32'd1664525+32'd1013904223; end endtask
    task run(input [2:0] op, input [9:0] len, input integer kind, input stalled, input legal);
        begin
            cmd_op=op; cmd_len=len;
            @(negedge clk); cmd_valid=1;
            @(negedge clk); cmd_valid=0;
            if (legal) begin
                sent=0;
                while (sent<len) begin
                    step; in_valid=!stalled || random[30:29]!=0;
                    step; in_x=sample(random,kind);
                    step; in_a=sample(random,kind==1 ? 1 : 0);
                    step; in_b=random;
                    @(posedge clk); if (in_valid && in_ready[0]) sent=sent+1;
                    @(negedge clk);
                end
                in_valid=0;
                while (!done[0]) begin
                    step; out_ready=!stalled || random[30:28]>2;
                    @(negedge clk);
                end
                out_ready=0;
            end else repeat (4) @(negedge clk);
        end
    endtask
    initial begin
        repeat (3) @(negedge clk); rst_n=1;
        for (round=0;round<8;round=round+1) begin
            run(0,256,round%4,round[0],1); run(0,640,round%4,round[0],1);
            run(2,640,round%4,round[0],1); run(3,640,round%4,round[0],1);
            run(4,256,round%4,round[0],1);
        end
        run(1,640,0,0,0); run(0,128,0,0,0); run(5,256,0,0,0); run(4,640,0,0,0);
        if (transfers!=8*(256+640*3+256) || errors!=4) failures=failures+1;
        if (failures) $display("FAIL lockstep failures=%0d",failures);
        else $display("PASS lockstep: %0d clocks, %0d outputs and %0d rejected commands identical to base",
                      compared,transfers,errors);
        $finish;
    end
endmodule
