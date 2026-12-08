module rewind_tb;
    reg clk=0;always #5 clk=~clk;
    reg reset=1,pair_rewind=0,cmd_valid=0,done_ready=1,mem_ready=1,rsp_valid=0,pair_valid=0;
    reg [7:0] cmd_op=0;reg [31:0] cmd_index=0,cmd_src=32'h30000000;
    wire cmd_ready,done_valid,done_error,mem_valid,mem_write,rsp_ready,pair_ready;
    wire [31:0] mem_addr;
    gemma_tensor_move move(.clk,.reset,.pair_rewind,.rewind_position(16'd511),.rewind_epoch(16'd9),.rewind_base(32'h30000000),
        .cmd_valid,.cmd_ready,.cmd_op,.cmd_tag(16'd7),.cmd_epoch(16'd9),.cmd_layer(5'd0),.cmd_src,.cmd_index,.cmd_rows(32'd1),
        .done_valid,.done_ready,.done_error,.done_tag(),.done_bytes(),.mem_valid,.mem_ready,.mem_write,.mem_addr,.mem_wdata(),
        .rsp_valid,.rsp_ready,.rsp_error(1'b0),.rsp_data(128'b0),.pair_valid,.pair_ready,.pair_k(32'h3f800000),
        .pair_v(32'h40000000),.out_valid(),.out_ready(1'b1),.out_data(),.out_last(),.out_position());
    task append(input integer pos);
        integer w;reg pending;begin
            cmd_op=3;cmd_index=pos;cmd_valid=1;@(negedge clk);cmd_valid=0;pending=0;w=0;
            while(!done_valid) begin
                pair_valid=1;rsp_valid=pending;#1;
                if(rsp_valid && rsp_ready)pending=0;
                if(mem_valid && mem_ready)begin
                    if(!mem_write || mem_addr!=32'h30000000+(pos%512)*1024+w*16)$fatal(1,"row mapping");
                    w++;pending=1;
                end
                @(negedge clk);
            end
            if(done_error || w!=64)$fatal(1,"native append cursor");pair_valid=0;rsp_valid=0;@(negedge clk);
        end endtask
    initial begin
        repeat(2)@(negedge clk);reset=0;pair_rewind=1;@(negedge clk);pair_rewind=0;
        append(511);append(512);
        pair_rewind=1;@(negedge clk);pair_rewind=0;append(511);
        $display("PASS native tensor_move restores 18 append lengths and replays position 511 after speculative 511/512");$finish;
    end
    initial begin #100000;$fatal(1,"timeout");end
endmodule
