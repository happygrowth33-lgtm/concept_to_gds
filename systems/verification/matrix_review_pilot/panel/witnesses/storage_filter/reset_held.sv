module witness;

reg clk=0, reset=0, in_valid=0, out_ready=1;
reg [63:0] in_query=0, in_vector=0;
reg [15:0] in_id=0;
reg [10:0] in_threshold=0;
wire in_ready,out_valid;
wire [15:0] out_id;
wire [10:0] out_distance;
storage_filter dut(.*);
task tick; begin #4; clk=1; #1; clk=0; #1; end endtask
task offer(input [63:0] q, v, input [15:0] id, input [10:0] limit); begin
    in_valid=1; in_query=q; in_vector=v; in_id=id; in_threshold=limit; #1;
    if(in_ready!==1) $fatal(1,"witness: required offer was not accepted");
    tick;
end endtask
task want(input [15:0] id,input [10:0] score); begin
    #1;
    if(out_valid!==1 || out_id!==id || out_distance!==score)
        $fatal(1,"witness: expected id=%h score=%d observed valid=%b id=%h score=%d",
            id,score,out_valid,out_id,out_distance);
end endtask

initial begin
reset=1; tick; reset=0; #1;
offer(0,3,14,10); out_ready=0; in_valid=0; want(14,3);
        reset=1; tick; reset=0; #1;
        if(out_valid!==0) $fatal(1,"witness: aborted result reappeared");
$display("WITNESS_PASS"); $finish;
end
endmodule
