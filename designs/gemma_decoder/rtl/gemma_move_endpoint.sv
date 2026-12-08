`timescale 1ns/1ps
`default_nettype none
// Decoder command adapter for real embedding and cache movement.
module gemma_move_endpoint (
    input wire clk, resetn,pair_rewind,input wire [15:0] rewind_position,input wire [31:0] rewind_base,
    input wire cmd_valid, output wire cmd_ready,
    input wire [7:0] cmd_op, cmd_layer,
    input wire [9:0] cmd_index,
    input wire [15:0] cmd_epoch, cmd_position,
    input wire [17:0] cmd_token_id,
    input wire [31:0] cmd_src0, cmd_src1, cmd_dst,
    output wire retire_valid, input wire retire_ready,
    output reg retire_fault,
    output reg [9:0] retire_index,
    output reg [15:0] retire_epoch, retire_position,
    output reg [31:0] retire_read_bytes, retire_write_bytes,

    output wire mem_valid, input wire mem_ready, output wire mem_write,
    output wire [31:0] mem_addr, output wire [127:0] mem_wdata,
    input wire rsp_valid, output wire rsp_ready,
    input wire rsp_error, input wire [127:0] rsp_data
);
    localparam [7:0] CACHE_BEGIN=1, EMBED=2, CACHE_APPEND=10;
    localparam [3:0] IDLE=0, ISSUE=1, EMBED_PACK=2, EMBED_WRITE=3, EMBED_ACK=4,
                     K_READ=5, K_WAIT=6, V_READ=7, V_WAIT=8, PAIR_FEED=9,
                     WAIT_MOVE=10, ABORT_MOVE=11, COMPLETE=12;
    reg [3:0] state;
    reg pending, pending_aux, request_locked, locked_aux;
    reg [7:0] op, layer;
    reg [17:0] token;
    reg [31:0] src0, src1, dest;
    reg [7:0] group_index;
    reg [1:0] scalar_index;
    reg [127:0] buffer, keys, values;
    reg vector_last;

    wire move_mem_valid, move_mem_write, move_rsp_ready;
    wire [31:0] move_addr;
    wire [127:0] move_wdata;
    wire move_cmd_ready, move_done_valid, move_error, move_out_valid, move_out_last, move_pair_ready;
    wire [15:0] move_tag;
    wire [31:0] move_bytes, move_out_data;
    wire aux_req = state == EMBED_WRITE || ((state == K_READ || state == V_READ) && !move_done_valid);
    wire aux_write = state == EMBED_WRITE;
    wire [31:0] aux_addr = (aux_write ? dest : state == K_READ ? src0 : src1) +
                           {20'd0,group_index,4'd0};
    // Retain response owner until its single transaction has been consumed.
    wire aux_selected = request_locked ? locked_aux : !move_mem_valid;
    assign mem_valid = resetn && !pending && (aux_selected ? aux_req || request_locked : move_mem_valid);
    assign mem_write = aux_selected ? aux_write : move_mem_write;
    assign mem_addr = aux_selected ? aux_addr : move_addr;
    assign mem_wdata = aux_selected ? buffer : move_wdata;
    wire aux_accept = mem_valid && mem_ready && aux_selected;
    wire move_accept = mem_valid && mem_ready && !aux_selected;
    wire aux_reply = pending && pending_aux && rsp_valid;
    wire move_reply = pending && !pending_aux && rsp_valid;
    wire aux_rsp_ready = state == EMBED_ACK || state == K_WAIT || state == V_WAIT;
    assign rsp_ready = pending && (pending_aux ? aux_rsp_ready : move_rsp_ready);
    assign cmd_ready = resetn && state == IDLE;
    assign retire_valid = resetn && state == COMPLETE;

    gemma_tensor_move move(
        .clk(clk), .reset(!resetn || state==ABORT_MOVE),.pair_rewind,.rewind_position,.rewind_base,.rewind_epoch(cmd_epoch),
        .cmd_valid(state==ISSUE), .cmd_ready(move_cmd_ready),
        .cmd_op(op==CACHE_BEGIN ? 8'd0 : op==EMBED ? 8'd1 : 8'd3),
        .cmd_tag({6'd0,retire_index}), .cmd_epoch(retire_epoch), .cmd_layer(layer[4:0]),
        .cmd_src(src0), .cmd_index(op==EMBED ? {14'd0,token} : {16'd0,retire_position}),
        .cmd_rows(32'd1),
        .done_valid(move_done_valid), .done_ready(state==WAIT_MOVE),
        .done_error(move_error), .done_tag(move_tag), .done_bytes(move_bytes),
        .mem_valid(move_mem_valid), .mem_ready(move_accept), .mem_write(move_mem_write),
        .mem_addr(move_addr), .mem_wdata(move_wdata),
        .rsp_valid(move_reply), .rsp_ready(move_rsp_ready), .rsp_error(rsp_error), .rsp_data(rsp_data),
        .pair_valid(state==PAIR_FEED), .pair_ready(move_pair_ready),
        .pair_k(keys[scalar_index*32 +: 32]), .pair_v(values[scalar_index*32 +: 32]),
        .out_valid(move_out_valid), .out_ready(state==EMBED_PACK), .out_data(move_out_data),
        .out_last(move_out_last), .out_position()
    );

    always @(posedge clk) begin
        if (!resetn) begin
            state <= IDLE;
            pending <= 0;
            pending_aux <= 0;
            request_locked <= 0;
            locked_aux <= 0;
            retire_fault <= 0;
            retire_index <= 0;
            retire_epoch <= 0;
            retire_position <= 0;
            retire_read_bytes <= 0;
            retire_write_bytes <= 0;
        end else begin
            if (mem_valid && !mem_ready) begin
                request_locked <= 1;
                locked_aux <= aux_selected;
            end
            if (mem_valid && mem_ready) begin
                request_locked <= 0;
                pending <= 1;
                pending_aux <= aux_selected;
            end else if (rsp_valid && rsp_ready) begin
                pending <= 0;
            end
            case (state)
                IDLE: if (cmd_valid) begin
                    op<=cmd_op; layer<=cmd_layer; token<=cmd_token_id;
                    src0<=cmd_src0; src1<=cmd_src1; dest<=cmd_dst;
                    retire_index<=cmd_index; retire_epoch<=cmd_epoch; retire_position<=cmd_position;
                    retire_fault<=0; retire_read_bytes<=0; retire_write_bytes<=0;
                    group_index<=0; scalar_index<=0;
                    if ((cmd_op!=CACHE_BEGIN && cmd_op!=EMBED && cmd_op!=CACHE_APPEND) ||
                        (cmd_op==EMBED && cmd_dst[3:0]!=0) ||
                        (cmd_op==CACHE_APPEND && (cmd_src0[3:0]!=0 || cmd_src1[3:0]!=0))) begin
                        retire_fault<=1;
                        state<=COMPLETE;
                    end else state<=ISSUE;
                end
                ISSUE: if (move_cmd_ready)
                    state <= op==EMBED ? EMBED_PACK : op==CACHE_APPEND ? K_READ : WAIT_MOVE;
                EMBED_PACK: begin
                    if (move_done_valid) begin
                        state<=WAIT_MOVE;
                    end else if (move_out_valid) begin
                        buffer[scalar_index*32 +: 32]<=move_out_data;
                        scalar_index<=scalar_index+1'b1;
                        if (scalar_index==3) begin
                            vector_last<=move_out_last;
                            state<=EMBED_WRITE;
                        end
                    end
                end
                EMBED_WRITE: if (aux_accept) state<=EMBED_ACK;
                EMBED_ACK: if (aux_reply) begin
                    if (rsp_error) state<=ABORT_MOVE;
                    else begin
                        retire_write_bytes<=retire_write_bytes+16;
                        group_index<=group_index+1'b1;
                        state<=vector_last ? WAIT_MOVE : EMBED_PACK;
                    end
                end
                K_READ: if (aux_accept) state<=K_WAIT;
                        else if (move_done_valid && !request_locked && !pending) state<=WAIT_MOVE;
                K_WAIT: if (aux_reply) begin
                    if (rsp_error) state<=ABORT_MOVE;
                    else begin
                        keys<=rsp_data;
                        retire_read_bytes<=retire_read_bytes+16;
                        state<=V_READ;
                    end
                end
                V_READ: if (aux_accept) state<=V_WAIT;
                        else if (move_done_valid && !request_locked && !pending) state<=WAIT_MOVE;
                V_WAIT: if (aux_reply) begin
                    if (rsp_error) state<=ABORT_MOVE;
                    else begin
                        values<=rsp_data;
                        retire_read_bytes<=retire_read_bytes+16;
                        state<=PAIR_FEED;
                    end
                end
                PAIR_FEED: begin
                    if (move_done_valid) state<=WAIT_MOVE;
                    else if (move_pair_ready) begin
                        scalar_index<=scalar_index+1'b1;
                        if (scalar_index==3) begin
                            group_index<=group_index+1'b1;
                            state<=group_index==63 ? WAIT_MOVE : K_READ;
                        end
                    end
                end
                WAIT_MOVE: if (move_done_valid) begin
                    retire_fault<=move_error || move_tag!={6'd0,retire_index};
                    if (op==EMBED) retire_read_bytes<=move_bytes;
                    if (op==CACHE_APPEND) retire_write_bytes<=move_bytes;
                    state<=COMPLETE;
                end
                ABORT_MOVE: if (!pending) begin
                    retire_fault<=1;
                    state<=COMPLETE;
                end
                COMPLETE: if (retire_ready) state<=IDLE;
                default: state<=IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
