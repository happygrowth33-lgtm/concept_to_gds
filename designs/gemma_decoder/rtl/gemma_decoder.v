`timescale 1ns/1ps
`default_nettype none
module gemma_decoder #(parameter DECK_FILE = "deck.hex") (
    input wire clk, resetn,
    input wire [31:0] line_probe_addr,
    output wire line_contained,
    input wire begin_valid,
    output wire begin_ready,
    input wire [15:0] begin_epoch,
    input wire [223:0] begin_bases,

    input wire token_valid,
    output wire token_ready,
    input wire [15:0] token_epoch, token_position,
    input wire [31:0] token_id,
    input wire token_gather,

    output wire cmd_valid,
    input wire cmd_ready,
    output wire [15:0] cmd_epoch, cmd_position,
    output wire [9:0] cmd_index,
    output wire [17:0] cmd_token_id,
    output wire [7:0] cmd_op, cmd_layer, cmd_head,
    output wire [31:0] cmd_width, cmd_rows,
    output wire [31:0] cmd_src0, cmd_src1, cmd_src2, cmd_dst,
    output wire [31:0] cmd_read_bytes, cmd_write_bytes,
    output wire [15:0] cmd_first_key, cmd_visible_keys,

    input wire retire_valid,
    output wire retire_ready,
    input wire retire_quiescent, retire_fault,
    input wire [15:0] retire_epoch, retire_position,
    input wire [9:0] retire_index,
    input wire [31:0] retire_read_bytes, retire_write_bytes, retire_token_id,

    output wire result_valid,
    input wire result_ready,
    output reg result_is_begin, result_has_token,
    output reg [1:0] result_status,
    output reg [31:0] result_token_id,
    output reg [31:0] issued_commands, retired_commands, stale_completions
);
    `include "deck.vh"
    localparam [2:0] IDLE=0, CHECK=1, FETCH=2, ISSUE=3, WAIT_RETIRE=4, RESPOND=5;
    localparam [1:0] OK=0, BAD_ARGUMENT=1, ENDPOINT_FAIL=2;
    localparam [7:0] OP_ROPE=8, OP_ATTENTION=11;
    reg [2:0] state;
    reg [31:0] arena_base [1:7];
    reg [63:0] arena_end [1:7];
    reg [2:0] check_i, check_j;
    reg session_valid, begin_job, gather_job;
    reg [15:0] epoch, position, next_position;
    reg [17:0] input_token;
    reg [9:0] pc;
    reg [319:0] deck[0:LAST_COMMAND];
    reg [319:0] command;
    initial $readmemh(DECK_FILE, deck);

    function [63:0] arena_length;
        input integer region;
        begin
            case (region)
                1: arena_length={32'd0,ARENA_1_BYTES};
                2: arena_length={32'd0,ARENA_2_BYTES};
                3: arena_length={32'd0,ARENA_3_BYTES};
                4: arena_length={32'd0,ARENA_4_BYTES};
                5: arena_length={32'd0,ARENA_5_BYTES};
                6: arena_length={32'd0,ARENA_6_BYTES};
                7: arena_length={32'd0,ARENA_7_BYTES};
                default: arena_length=0;
            endcase
        end
    endfunction

    function [31:0] address;
        input [31:0] stored;
        begin
            if (stored[31:28] == 0) address=0;
            else address=arena_base[stored[30:28]] + {4'd0,stored[27:0]};
        end
    endfunction

    wire global_layer = command[48];
    wire [15:0] total_keys = position + 1'b1;
    wire [31:0] rotary_offset =
        {6'd0,position,10'd0} + (global_layer ? {6'd0,MAX_POSITION,10'd0} : 32'd0);
    assign cmd_epoch = epoch;
    assign cmd_position = position;
    assign cmd_index = pc;
    assign cmd_token_id = input_token;
    assign cmd_op = command[7:0];
    assign cmd_layer = command[39:32];
    assign cmd_head = command[47:40];
    assign cmd_width = command[95:64];
    assign cmd_rows = command[127:96];
    assign cmd_src0 = address(command[159:128]);
    assign cmd_src1 = address(command[191:160]) + (cmd_op == OP_ROPE ? rotary_offset : 32'd0);
    assign cmd_src2 = address(command[223:192]);
    assign cmd_dst  = address(command[255:224]);
    assign cmd_first_key = global_layer || total_keys <= 512 ? 16'd0 : total_keys - 16'd512;
    assign cmd_visible_keys = total_keys - cmd_first_key;
    assign cmd_read_bytes = command[287:256] +
        (cmd_op == OP_ATTENTION ? {6'd0,cmd_visible_keys,10'd0} : 32'd0);
    assign cmd_write_bytes = command[319:288];

    assign begin_ready = resetn && state == IDLE;
    assign token_ready = begin_ready && !begin_valid;
    assign cmd_valid = resetn && state == ISSUE;
    assign retire_ready = resetn && state == WAIT_RETIRE;
    assign result_valid = resetn && state == RESPOND;
    wire terminal_token = pc == LAST_COMMAND || (!gather_job && pc == WARMUP_LAST);
    wire retire_match = retire_epoch == epoch && retire_position == position && retire_index == pc;
    wire current_range_ok = arena_base[check_i] != 0 && arena_base[check_i][3:0] == 0 &&
                            arena_end[check_i] <= 64'h0000000080000000;
    wire current_pair_ok = arena_end[check_i] <= {32'd0,arena_base[check_j]} ||
                           arena_end[check_j] <= {32'd0,arena_base[check_i]};

    // Both ends of an aligned candidate line must lie in the same local arena.
    // Partial lines at even legal, non-page-aligned bases fall back to one beat.
    wire [4:0] line_in_arena;
    genvar region;
    for (region=2; region<=6; region=region+1) begin : line_ranges
        // The candidate starts at byte 00 and ends at FF. Its final byte
        // precedes the exclusive arena end exactly when its line index is lower.
        wire [23:0] page = line_probe_addr[31:8];
        wire [23:0] first_page = arena_base[region][31:8];
        wire [55:0] end_page = arena_end[region][63:8];
        assign line_in_arena[region-2] = page < end_page &&
            (page > first_page || (page == first_page && arena_base[region][7:0] == 0));
    end
    assign line_contained = state==WAIT_RETIRE && session_valid && (|line_in_arena);

    integer i;
    always @(posedge clk) begin
        if (!resetn) begin
            state <= IDLE;
            session_valid <= 0;
            begin_job <= 0;
            gather_job <= 0;
            epoch <= 0;
            position <= 0;
            next_position <= 0;
            input_token <= 0;
            pc <= 0;
            check_i <= 1;
            check_j <= 1;
            result_is_begin <= 0;
            result_has_token <= 0;
            result_status <= OK;
            result_token_id <= 0;
            issued_commands <= 0;
            retired_commands <= 0;
            stale_completions <= 0;
            command <= 0;
        end else begin
            case (state)
                IDLE: if (begin_valid) begin
                    begin_job <= 1;
                    result_is_begin <= 1;
                    result_has_token <= 0;
                    result_token_id <= 0;
                    if (begin_epoch == 0 || begin_epoch == epoch) begin
                        result_status <= BAD_ARGUMENT;
                        state <= RESPOND;
                    end else begin
                        session_valid <= 0;
                        epoch <= begin_epoch;
                        position <= 0;
                        next_position <= 0;
                        input_token <= 0;
                        pc <= 0;
                        check_i <= 1;
                        check_j <= 1;
                        for (i=1; i<=7; i=i+1) begin
                            arena_base[i] <= begin_bases[(i-1)*32 +: 32];
                            arena_end[i] <= {32'd0,begin_bases[(i-1)*32 +: 32]} + arena_length(i);
                        end
                        state <= CHECK;
                    end
                end else if (token_valid) begin
                    begin_job <= 0;
                    result_is_begin <= 0;
                    result_has_token <= 0;
                    result_token_id <= 0;
                    if (!session_valid || token_epoch != epoch || token_position != next_position ||
                        token_position >= MAX_POSITION || token_id >= 262144) begin
                        result_status <= BAD_ARGUMENT;
                        state <= RESPOND;
                    end else begin
                        position <= token_position;
                        input_token <= token_id[17:0];
                        gather_job <= token_gather;
                        pc <= 10'd1;
                        state <= FETCH;
                    end
                end
                CHECK: begin
                    if ((check_i == check_j && !current_range_ok) ||
                        (check_i != check_j && !current_pair_ok)) begin
                        result_status <= BAD_ARGUMENT;
                        state <= RESPOND;
                    end else if (check_i == check_j) begin
                        check_j <= 1;
                        if (check_i == 7) state <= FETCH;
                        else check_i <= check_i + 1'b1;
                    end else begin
                        check_j <= check_j + 1'b1;
                    end
                end
                FETCH: begin
                    command <= deck[pc];
                    state <= ISSUE;
                end
                ISSUE: if (cmd_ready) begin
                    issued_commands <= issued_commands + 1'b1;
                    state <= WAIT_RETIRE;
                end
                WAIT_RETIRE: if (retire_valid) begin
                    if (!retire_match || !retire_quiescent) begin
                        stale_completions <= stale_completions + 1'b1;
                    end else begin
                        retired_commands <= retired_commands + 1'b1;
                        if (retire_fault || retire_read_bytes != cmd_read_bytes ||
                            retire_write_bytes != cmd_write_bytes ||
                            (!begin_job && terminal_token && gather_job && retire_token_id >= 262144)) begin
                            session_valid <= 0;
                            result_status <= ENDPOINT_FAIL;
                            state <= RESPOND;
                        end else if (begin_job || terminal_token) begin
                            result_status <= OK;
                            session_valid <= 1;
                            if (!begin_job) begin
                                next_position <= position + 1'b1;
                                result_has_token <= gather_job;
                                result_token_id <= gather_job ? retire_token_id : 32'd0;
                            end
                            state <= RESPOND;
                        end else begin
                            pc <= pc + 1'b1;
                            state <= FETCH;
                        end
                    end
                end
                RESPOND: if (result_ready) state <= IDLE;
                default: state <= IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
