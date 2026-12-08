module bridge_tb;
 reg sys_clk=0,head_clk=0,sys_resetn=0,head_resetn=0;
 reg s_cmd_valid=0,s_retire_ready=0,h_cmd_ready=0,h_retire_valid=0;
 reg [241:0] s_cmd_data=0; reg [124:0] h_retire_data=0;
 wire s_cmd_ready,s_retire_valid,h_cmd_valid,h_retire_ready;
 wire [241:0] h_cmd_data;wire [124:0] s_retire_data;
 integer sys_half=4,head_half=3;
 gemma_head_cdc_bridge dut(.*);
 initial begin if ($value$plusargs("SYS=%d",sys_half)); forever #(sys_half) sys_clk=~sys_clk;end
 initial begin if ($value$plusargs("HEAD=%d",head_half)); #1;forever #(head_half) head_clk=~head_clk;end
 task send(input [241:0] cmd,input [124:0] response);
 begin
   @(negedge sys_clk);while (!s_cmd_ready) @(negedge sys_clk);
   s_cmd_valid=1;s_cmd_data=cmd;@(negedge sys_clk);s_cmd_valid=0;s_cmd_data=~cmd;
   while (!h_cmd_valid) @(negedge head_clk);
   repeat(4) begin @(negedge head_clk);if (!h_cmd_valid || h_cmd_data!==cmd || s_cmd_ready) $fatal(1,"command stall");end
   h_cmd_ready=1;@(negedge head_clk);h_cmd_ready=0;
   while (!h_retire_ready) @(negedge head_clk);
   h_retire_valid=1;h_retire_data=response;@(negedge head_clk);h_retire_valid=0;h_retire_data=~response;
   while (!s_retire_valid) @(negedge sys_clk);
   repeat(4) begin @(negedge sys_clk);if (!s_retire_valid || s_retire_data!==response || s_cmd_ready) $fatal(1,"retire stall");end
   s_retire_ready=1;@(negedge sys_clk);s_retire_ready=0;
 end endtask
 initial begin
   #100;sys_resetn=1;head_resetn=1;
   send({242{1'b1}},125'h123456789abcdef);send(242'h123456789abcdef,{125{1'b1}});
   @(negedge sys_clk);while(!s_cmd_ready) @(negedge sys_clk); s_cmd_valid=1;s_cmd_data=17;@(negedge sys_clk); s_cmd_valid=0;
   wait(h_cmd_valid); #1; sys_resetn=0;head_resetn=0;#100;
   if (h_cmd_valid || s_retire_valid || s_cmd_ready) $fatal(1,"paired reset did not clear bridge");
   sys_resetn=1;head_resetn=1;
   send(242'h1aa55cc00,125'h55aa); $display("PASS three held payload round trips, coordinated mid-command reset, half-periods %0d/%0d",sys_half,head_half);
   $finish;
 end
 initial begin #5000;$fatal(1,"timeout");end
endmodule
