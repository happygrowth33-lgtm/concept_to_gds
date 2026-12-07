`timescale 1ns/1ps
`default_nettype none
module gemma_decoder_system #(parameter DECK_FILE = "deck.hex") (
    input wire clk, resetn,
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

    input wire external_retire_valid,
    output wire external_retire_ready,
    input wire external_retire_quiescent, external_retire_fault,
    input wire [15:0] external_retire_epoch, external_retire_position,
    input wire [9:0] external_retire_index,
    input wire [31:0] external_retire_read_bytes, external_retire_write_bytes, external_retire_token_id,

    output wire result_valid,
    input wire result_ready,
    output reg result_is_begin, result_has_token,
    output reg [1:0] result_status,
    output reg [31:0] result_token_id,
    output reg [31:0] issued_commands, retired_commands, stale_completions,
    output wire m_axi_arvalid, input wire m_axi_arready, output wire [31:0] m_axi_araddr,
    output wire [7:0] m_axi_arlen, output wire [2:0] m_axi_arsize, output wire [1:0] m_axi_arburst,
    input wire m_axi_rvalid, output wire m_axi_rready, input wire [127:0] m_axi_rdata,
    input wire [1:0] m_axi_rresp, input wire m_axi_rlast,
    output wire m_axi_awvalid, input wire m_axi_awready, output wire [31:0] m_axi_awaddr,
    output wire [7:0] m_axi_awlen, output wire [2:0] m_axi_awsize, output wire [1:0] m_axi_awburst,
    output wire m_axi_wvalid, input wire m_axi_wready, output wire [127:0] m_axi_wdata,
    output wire [15:0] m_axi_wstrb, output wire m_axi_wlast,
    input wire m_axi_bvalid, output wire m_axi_bready, input wire [1:0] m_axi_bresp
);
    wire move_selected = cmd_op==1 || cmd_op==2 || cmd_op==10;
    wire vector_selected = cmd_op==3 || cmd_op==4 || cmd_op==8 || cmd_op==9 || cmd_op==12;
    wire integrated = move_selected || vector_selected;
    wire scheduler_valid, scheduler_ready, retire_active;
    wire move_ready, move_valid, move_fault;
    wire vector_ready, vector_valid, vector_fault;
    wire [9:0] move_index, vector_index;
    wire [15:0] move_epoch, move_position, vector_epoch, vector_position;
    wire [31:0] move_read_bytes, move_write_bytes, vector_read_bytes, vector_write_bytes;
    assign cmd_valid=scheduler_valid && !integrated;
    assign scheduler_ready=move_selected ? move_ready : vector_selected ? vector_ready : cmd_ready;
    assign external_retire_ready=retire_active && !integrated;

    gemma_decoder #(.DECK_FILE(DECK_FILE)) scheduler(
        .cmd_valid(scheduler_valid), .cmd_ready(scheduler_ready),
        .retire_valid(move_selected ? move_valid : vector_selected ? vector_valid : external_retire_valid),
        .retire_ready(retire_active),
        .retire_quiescent(integrated ? 1'b1 : external_retire_quiescent),
        .retire_fault(move_selected ? move_fault : vector_selected ? vector_fault : external_retire_fault),
        .retire_epoch(move_selected ? move_epoch : vector_selected ? vector_epoch : external_retire_epoch),
        .retire_position(move_selected ? move_position : vector_selected ? vector_position : external_retire_position),
        .retire_index(move_selected ? move_index : vector_selected ? vector_index : external_retire_index),
        .retire_read_bytes(move_selected ? move_read_bytes : vector_selected ? vector_read_bytes : external_retire_read_bytes),
        .retire_write_bytes(move_selected ? move_write_bytes : vector_selected ? vector_write_bytes : external_retire_write_bytes),
        .retire_token_id(external_retire_token_id), .*
    );
    wire mem_valid, mem_ready, mem_write, rsp_valid, rsp_ready, rsp_error;
    wire [31:0] mem_addr;
    wire [127:0] mem_wdata, rsp_data;
    wire mover_mem_valid, mover_mem_write, mover_rsp_ready;
    wire vector_mem_valid, vector_mem_write, vector_rsp_ready;
    wire [31:0] mover_mem_addr, vector_mem_addr;
    wire [127:0] mover_mem_data, vector_mem_data;
    assign mem_valid=move_selected ? mover_mem_valid : vector_selected && vector_mem_valid;
    assign mem_write=move_selected ? mover_mem_write : vector_mem_write;
    assign mem_addr=move_selected ? mover_mem_addr : vector_mem_addr;
    assign mem_wdata=move_selected ? mover_mem_data : vector_mem_data;
    assign rsp_ready=move_selected ? mover_rsp_ready : vector_selected && vector_rsp_ready;

    gemma_move_endpoint movement(
        .cmd_valid(scheduler_valid && move_selected), .cmd_ready(move_ready),
        .retire_valid(move_valid), .retire_ready(retire_active && move_selected),
        .retire_fault(move_fault), .retire_index(move_index),
        .retire_epoch(move_epoch), .retire_position(move_position),
        .retire_read_bytes(move_read_bytes), .retire_write_bytes(move_write_bytes),
        .mem_valid(mover_mem_valid), .mem_ready(mem_ready && move_selected), .mem_write(mover_mem_write),
        .mem_addr(mover_mem_addr), .mem_wdata(mover_mem_data),
        .rsp_valid(rsp_valid && move_selected), .rsp_ready(mover_rsp_ready), .*
    );
    gemma_vector_endpoint vector_memory(
        .cmd_valid(scheduler_valid && vector_selected), .cmd_ready(vector_ready),
        .retire_valid(vector_valid), .retire_ready(retire_active && vector_selected),
        .retire_fault(vector_fault), .retire_index(vector_index),
        .retire_epoch(vector_epoch), .retire_position(vector_position),
        .retire_read_bytes(vector_read_bytes), .retire_write_bytes(vector_write_bytes),
        .mem_valid(vector_mem_valid), .mem_ready(mem_ready && vector_selected), .mem_write(vector_mem_write),
        .mem_addr(vector_mem_addr), .mem_wdata(vector_mem_data),
        .rsp_valid(rsp_valid && vector_selected), .rsp_ready(vector_rsp_ready), .*
    );
    gemma_tensor_axi transport(.reset(!resetn), .*);
endmodule
`default_nettype wire
