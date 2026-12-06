module witness;

reg clk=0, reset=0, in_valid=0, in_last=0, out_ready=1;
reg [31:0] in_a=0,in_b=0;
wire in_ready,out_valid,out_last;
wire [127:0] out_data;
gemm_tile dut(.*);
task tick; begin #4; clk=1; #1; clk=0; #1; end endtask
task beat(input [31:0] a,b,input last); begin
    in_valid=1; in_last=last; in_a=a; in_b=b; #1;
    if(in_ready!==1) $fatal(1,"witness: input rejected");
    tick; in_valid=0;
end endtask
task want(input [127:0] data,input last); begin
    #1;
    if(out_valid!==1 || out_data!==data || out_last!==last)
        $fatal(1,"witness: expected %h last=%b observed valid=%b data=%h last=%b",
            data,last,out_valid,out_data,out_last);
end endtask

initial begin
reset=1; tick; reset=0; #1;
beat(1,2,1); repeat(3) tick;
        in_valid=1; in_last=1; in_a=3; in_b=5; #1;
        if(out_valid!==1 || out_last!==1 || in_ready!==0)
            $fatal(1,"witness: simultaneous tile boundary handshakes");
$display("WITNESS_PASS"); $finish;
end
endmodule
