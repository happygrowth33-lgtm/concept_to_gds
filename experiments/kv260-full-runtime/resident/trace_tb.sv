`timescale 1ns/1ps
// Host transcript drives the real controller; programmable arithmetic responses replay the independent reference.
module trace_tb;
    `include "deck.vh"
    reg clk=0,resetn=0;
    always #5 clk=!clk;
    reg begin_valid=0,token_valid=0,token_gather=0;
    reg [15:0] begin_epoch=1,token_epoch=1,token_position=0;
    reg [31:0] token_id=0;
    reg [223:0] begin_bases={32'h40000000,32'h38000000,32'h30000000,32'h20000000,32'h10000000,32'h09000000,32'h01000000};
    wire begin_ready,token_ready,cmd_valid,retire_ready,result_valid,result_is_begin,result_has_token;
    reg cmd_ready=0,retire_valid=0,retire_quiescent=1,retire_fault=0,result_ready=0;
    wire [15:0] cmd_epoch,cmd_position,cmd_first_key,cmd_visible_keys;
    wire [9:0] cmd_index;
    wire [17:0] cmd_token_id;
    wire [7:0] cmd_op,cmd_layer,cmd_head;
    wire [31:0] cmd_width,cmd_rows,cmd_src0,cmd_src1,cmd_src2,cmd_dst,cmd_read_bytes,cmd_write_bytes;
    reg [15:0] retire_epoch,retire_position;
    reg [9:0] retire_index;
    reg [31:0] retire_read_bytes,retire_write_bytes,retire_token_id;
    wire [1:0] result_status;
    wire [31:0] result_token_id,issued_commands,retired_commands,stale_completions;
    gemma_decoder dut(.*);
    reg [319:0] rom[0:LAST_COMMAND];
    integer f,parsed,pos=0,input_id,expected_id,gather,pc,total=0,last;

    task automatic finish_op(input integer index,input integer expected);
        begin
            do @(negedge clk); while (!cmd_valid);
            if(cmd_index!==index[9:0] || cmd_op!==rom[index][7:0] || cmd_epoch!==16'd1 ||
               cmd_position!==token_position || cmd_token_id!==token_id[17:0])
                $fatal(1,"command identity");
            if(cmd_op==11 && (cmd_first_key!==0 || cmd_visible_keys!==token_position+16'd1))
                $fatal(1,"public prompt causal window");
            retire_epoch=cmd_epoch;retire_position=cmd_position;retire_index=cmd_index;
            retire_read_bytes=cmd_read_bytes;retire_write_bytes=cmd_write_bytes;retire_token_id=expected;
            cmd_ready=1; @(negedge clk);cmd_ready=0;
            if(!retire_ready)$fatal(1,"retirement handshake");
            retire_valid=1;@(negedge clk);retire_valid=0;
            total=total+1;
        end
    endtask

    task automatic check_result(input bit is_begin,input bit has_token,input integer want);
        begin
            do @(negedge clk); while(!result_valid);
            if(result_status!==0 || result_is_begin!==is_begin || result_has_token!==has_token ||
               result_token_id!==want || (issued_commands!==total) || (retired_commands!==total) || stale_completions!==0)
                $fatal(1,"incorrect completion, expected token %0d, got %0d at position %0d",want,result_token_id,pos);
            result_ready=1;@(negedge clk);result_ready=0;
        end
    endtask

    initial begin
        $readmemh("deck.hex",rom);
        f=$fopen("token-trace.txt","r"); if(!f)$fatal(1,"transcript missing");
        repeat(3) @(negedge clk);resetn=1;
        @(negedge clk);begin_valid=1;@(negedge clk);begin_valid=0;
        finish_op(0,0);check_result(1,0,0);
        while(!$feof(f)) begin
            parsed=$fscanf(f,"%d %d %d\n", input_id,gather,expected_id);
            if(parsed!=3)$fatal(1,"bad input");
            token_position=pos;token_id=input_id;token_gather=gather;token_valid=1;
            @(negedge clk);token_valid=0;
            last=gather?LAST_COMMAND:WARMUP_LAST;
            for(pc=1;pc<=last;pc=pc+1) finish_op(pc,(pc==LAST_COMMAND)?expected_id:0);
            check_result(0,gather,expected_id);pos=pos+1;
        end
        $display("PASS real controller positions=%0d issued=%0d retired=%0d stale=%0d",pos,issued_commands,retired_commands,stale_completions);
        $finish;
    end
    initial begin #10000000;$fatal(1,"timeout");end
endmodule
