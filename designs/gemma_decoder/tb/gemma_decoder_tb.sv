`timescale 1ns/1ps
module gemma_decoder_tb #(parameter integer LONG_CONTEXT=0);
    `include "deck.vh"
    localparam [223:0] BASES={
        32'h40000000,32'h38000000,32'h30000000,32'h20000000,
        32'h10000000,32'h09000000,32'h01000000
    };
    reg clk=0,resetn=0;
    always #5 clk=!clk;
    reg begin_valid=0, token_valid=0, token_gather=0;
    wire begin_ready, token_ready;
    reg [223:0] begin_bases=BASES;
    reg [15:0] begin_epoch=0, token_epoch=0, token_position=0;
    reg [31:0] token_id=0;

    wire cmd_valid;
    reg cmd_ready=0;
    wire [15:0] cmd_epoch,cmd_position;
    wire [9:0] cmd_index;
    wire [17:0] cmd_token_id;
    wire [7:0] cmd_op,cmd_layer,cmd_head;
    wire [31:0] cmd_width,cmd_rows,cmd_src0,cmd_src1,cmd_src2,cmd_dst;
    wire [31:0] cmd_read_bytes,cmd_write_bytes;
    wire [15:0] cmd_first_key,cmd_visible_keys;

    reg retire_valid=0,retire_quiescent=0,retire_fault=0;
    wire retire_ready;
    reg [15:0] retire_epoch=0,retire_position=0;
    reg [9:0] retire_index=0;
    reg [31:0] retire_read_bytes=0,retire_write_bytes=0,retire_token_id=0;
    wire result_valid,result_is_begin,result_has_token;
    reg result_ready=0;
    wire [1:0] result_status;
    wire [31:0] result_token_id,issued_commands,retired_commands,stale_completions;
    gemma_decoder dut(.line_probe_addr(32'd0),.line_contained(),.*);

    localparam integer RETIREMENTS=1 + WARMUP_LAST + LAST_COMMAND;
    reg [383:0] oracle[0:RETIREMENTS-1];
    wire [383:0] active={
        cmd_visible_keys,cmd_first_key,cmd_position,6'd0,cmd_index,
        cmd_write_bytes,cmd_read_bytes,cmd_dst,cmd_src2,cmd_src1,cmd_src0,
        cmd_rows,cmd_width,15'd0,cmd_layer==5 || cmd_layer==11 || cmd_layer==17,
        cmd_head,cmd_layer,24'd0,cmd_op
    };
    integer checks=0;

    task automatic init(input [15:0] e,input [223:0] bases);
        begin
            @(negedge clk); begin_valid=1; begin_epoch=e; begin_bases=bases;
            @(posedge clk); if (!begin_ready) $fatal(1,"begin stalled");
            @(negedge clk); begin_valid=0;
        end
    endtask

    task automatic token(input [15:0] e,p,input [31:0] i,input bit gather);
        begin
            @(negedge clk);
            token_valid=1; token_epoch=e; token_position=p; token_id=i; token_gather=gather;
            @(posedge clk); if (!token_ready) $fatal(1,"token command stalled");
            @(negedge clk); token_valid=0;
        end
    endtask

    task automatic response(input [1:0] status,input bit from_begin,gather,input [31:0] id);
        begin
            wait(result_valid);
            repeat (3) begin
                @(negedge clk);
                if (!result_valid || result_status!==status || result_is_begin!==from_begin ||
                    result_has_token!==gather || result_token_id!==id || cmd_valid)
                    $fatal(1,"unexpected or unstable command result");
            end
            result_ready=1;
            @(negedge clk); result_ready=0;
        end
    endtask

    task automatic endpoint(input bit match_count,inject_stale,
                            input [15:0] echo_epoch,input [31:0] out_token);
        reg [383:0] saved;
        begin
            wait(cmd_valid); @(negedge clk);
            saved=active;
            if (cmd_epoch!==echo_epoch) $fatal(1,"command epoch was lost");
            if (match_count) begin
                if (checks >= RETIREMENTS || saved!==oracle[checks])
                    $fatal(1,"descriptor %0d mismatch actual %h expected %h",checks,saved,oracle[checks]);
                checks=checks+1;
            end
            repeat(1+checks%3) begin
                @(negedge clk);
                if (active!==saved || !cmd_valid) $fatal(1,"descriptor changed under backpressure");
            end
            cmd_ready=1;
            @(negedge clk);
            cmd_ready=0;
            if (!retire_ready || cmd_valid) $fatal(1,"multiple commands outstanding");
            retire_epoch=echo_epoch; retire_position=saved[351:336]; retire_index=saved[329:320];
            retire_read_bytes=saved[287:256]; retire_write_bytes=saved[319:288];
            retire_token_id=out_token;
            retire_fault=0;
            if (inject_stale) begin
                retire_index=retire_index^10'h200;
                retire_valid=1; retire_quiescent=1;
                @(negedge clk);
                if (!retire_ready || result_valid || cmd_valid) $fatal(1,"stale completion released slot");
                retire_index=retire_index^10'h200;
                retire_quiescent=0;
                @(negedge clk);
                if (!retire_ready || result_valid || cmd_valid) $fatal(1,"unquiesced completion released slot");
                retire_valid=0;
                @(negedge clk);
            end
            if (!match_count) retire_write_bytes=retire_write_bytes+1;
            retire_valid=1; retire_quiescent=1;
            @(negedge clk);
            retire_valid=0;
        end
    endtask

    integer checked_attn=0;
    task automatic long_endpoint(input [15:0] pos,input [9:0] idx);
        integer start_key, count_keys;
        begin
            do @(negedge clk); while (!cmd_valid);
            if (cmd_epoch!==3 || cmd_position!==pos || cmd_index!==idx)
                $fatal(1,"wrong long-context command identity");
            if (cmd_op==11) begin
                start_key=((cmd_layer==5 || cmd_layer==11 || cmd_layer==17) || pos<512) ? 0 : pos-511;
                count_keys=pos-start_key+1;
                if (cmd_first_key!==start_key || cmd_visible_keys!==count_keys ||
                    cmd_read_bytes!==4096+1024*count_keys || cmd_src1!==32'h30000000)
                    $fatal(1,"bad causal interval layer=%0d pos=%0d",cmd_layer,pos);
                checked_attn=checked_attn+1;
            end
            retire_epoch=cmd_epoch; retire_index=cmd_index; retire_position=cmd_position;
            retire_read_bytes=cmd_read_bytes; retire_write_bytes=cmd_write_bytes;
            retire_token_id=0;
            cmd_ready=1;
            @(negedge clk); cmd_ready=0;
            retire_valid=1; retire_quiescent=1;
            @(negedge clk); retire_valid=0;
        end
    endtask

    integer i, pos;
    initial begin
        $readmemh("expected.hex",oracle);
        repeat(4) @(negedge clk); resetn=1;
        token(1,0,2,0); response(1,0,0,0);
        init(1,{BASES[223:128],BASES[31:0],BASES[95:0]});
        response(1,1,0,0);
        if(issued_commands) $fatal(1,"invalid span issued an operation");
        init(2,BASES); endpoint(1,1,2,0); response(0,1,0,0);
        token(2,1,2,0); response(1,0,0,0);
        token(2,0,2,0);
        for(i=0;i<WARMUP_LAST;i=i+1) endpoint(1,i==10,2,0);
        response(0,0,0,0);
        token(2,1,9079,1);
        for(i=0;i<LAST_COMMAND;i=i+1) endpoint(1,i==240,2,236761);
        response(0,0,1,236761);
        if(checks!==RETIREMENTS || retired_commands!==RETIREMENTS || stale_completions!==6)
            $fatal(1,"unexpected operation totals");
        token(2,2,236761,1); endpoint(0,0,2,0); response(2,0,0,0);
        token(2,2,236761,1); response(1,0,0,0);
        init(2,BASES); response(1,1,0,0);
        if (LONG_CONTEXT != 0) begin
            if (MAX_POSITION<788) $fatal(1,"long scenario requires a larger compiled profile");
            init(3,BASES); long_endpoint(0,0); response(0,1,0,0);
            for(pos=0;pos<788;pos=pos+1) begin
                token(3,pos[15:0],2,0);
                for(i=1;i<=WARMUP_LAST;i=i+1) long_endpoint(pos[15:0],i[9:0]);
                response(0,0,0,0);
            end
            if (checked_attn!=788*18) $fatal(1,"missing long context commands");
            $display("PASS controller-only causal windows at 788 positions across %0d attention commands",checked_attn);
        end
        $display("PASS %0d checked descriptor retirements, warm-up and decode, invalid aliases/positions, stale/partial completions and poisoned epoch",checks);
        $finish;
    end
    initial begin repeat(LONG_CONTEXT ? 3500000 : 40000) @(posedge clk); $fatal(1,"decoder scheduling deadline"); end
endmodule
