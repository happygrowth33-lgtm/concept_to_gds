`timescale 1ns/1ps
module ranges_tb;
    `include "deck.vh"
    localparam [223:0] bases={32'h40000000,32'h38000000,32'h30000000,32'h20000000,
                              32'h10000000,32'h09000000,32'h01000000};
    reg clk=0,resetn=0,begin_valid=0,token_valid=0,retire_valid=0;
    always #5 clk=!clk;
    reg [223:0] begin_bases;
    reg [15:0] epoch;
    reg [31:0] line_probe_addr;
    wire line_contained,retire_ready,result_valid;
    wire [1:0] result_status;
    wire [15:0] cmd_epoch,cmd_position;
    wire [9:0] cmd_index;
    wire [31:0] cmd_read_bytes,cmd_write_bytes;
    gemma_decoder dut(.clk(clk),.resetn(resetn),.begin_bases(begin_bases),
        .begin_epoch(epoch),.begin_valid(begin_valid),.token_valid(token_valid),.token_epoch(epoch),
        .token_position(16'd0),.token_id(32'd2),.token_gather(1'b0),.cmd_ready(1'b1),
        .cmd_epoch(cmd_epoch),.cmd_position(cmd_position),.cmd_index(cmd_index),
        .cmd_read_bytes(cmd_read_bytes),.cmd_write_bytes(cmd_write_bytes),
        .retire_valid(retire_valid),.retire_ready(retire_ready),.retire_quiescent(1'b1),.retire_fault(1'b0),
        .retire_epoch(cmd_epoch),.retire_position(cmd_position),.retire_index(cmd_index),
        .retire_read_bytes(cmd_read_bytes),.retire_write_bytes(cmd_write_bytes),.retire_token_id(32'd0),
        .result_valid(result_valid),.result_ready(1'b1),.result_status(result_status),
        .line_probe_addr(line_probe_addr),.line_contained(line_contained));
    integer n,r,offset,probes=0;
    reg [31:0] base,size;
    task probe(input integer d);
        reg [31:0] first;
        reg expected;
        begin
            line_probe_addr=d;
            first=d & 32'hffffff00;
            expected=r>=2 && r<=6 && first>=base && {1'b0,first}+33'd256<={1'b0,base}+size;
            #1;
            if(line_contained!==expected)
                $fatal(1,"range %0d base=%h address=%h expected=%b",r,base,d,expected);
            probes++;
        end
    endtask
    initial begin
        for (offset=0;offset<256;offset+=16) begin
            resetn=0; repeat(2) @(negedge clk); resetn=1; epoch=offset/16+1;
            for(r=1;r<=7;r++) begin_bases[(r-1)*32+:32]=bases[(r-1)*32+:32]+offset;
            begin_valid=1; @(negedge clk); begin_valid=0;
            wait(retire_ready); @(negedge clk);
            line_probe_addr=32'h20000200; #1;
            if(line_contained) $fatal(1,"span exposed before epoch initialization");
            retire_valid=1; @(negedge clk); retire_valid=0;
            if(!result_valid || result_status!=0) $fatal(1,"begin");
            @(negedge clk); token_valid=1; @(negedge clk); token_valid=0;
            wait(retire_ready);
            for(r=1;r<=7;r++) begin
                base=begin_bases[(r-1)*32+:32];
                case(r)
                  1:size=ARENA_1_BYTES; 2:size=ARENA_2_BYTES; 3:size=ARENA_3_BYTES;
                  4:size=ARENA_4_BYTES; 5:size=ARENA_5_BYTES; 6:size=ARENA_6_BYTES; 7:size=ARENA_7_BYTES;
                endcase
                for(n=-256;n<=512;n+=16) begin probe(base+n); probe(base+size+n); end
            end
            r=0; probe(0); probe(32'h80000000); probe(32'hfffffff0);
        end
        $display("PASS scheduler registered containment: %0d probes, all 16 legal base offsets",probes);
        $finish;
    end
endmodule
