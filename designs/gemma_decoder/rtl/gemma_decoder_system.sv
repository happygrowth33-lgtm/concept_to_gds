`timescale 1ns/1ps
`default_nettype none
module gemma_decoder_system #(parameter DECK_FILE = "deck.hex", parameter READ_LINES=0) (
    input wire clk, resetn,
    input wire begin_valid,
    output wire begin_ready,
    input wire [15:0] begin_epoch,
    input wire [223:0] begin_bases,

    input wire token_valid,
    output wire token_ready,
    input wire [15:0] token_epoch, token_position,
    input wire [31:0] token_id,
    input wire token_gather,token_pair,input wire [31:0] token_second_id,pair_scratch,
    output wire cmd_shared,kv_commit,first_published,output wire [31:0] cmd_second_src0,cmd_second_dst,
    input wire second_retire_ok,second_only_failed,

    output wire local_memory_idle,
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
    wire [3:0] local_select = {
        cmd_op==11,
        cmd_op==5 || cmd_op==7,
        cmd_op==3 || cmd_op==4 || cmd_op==8 || cmd_op==9 || cmd_op==12,
        cmd_op==1 || cmd_op==2 || cmd_op==10
    };
    wire local_route = |local_select;
    wire [1:0] active = local_select[3] ? 2'd3 : local_select[2] ? 2'd2 : local_select[1] ? 2'd1 : 2'd0;
    wire scheduler_valid,scheduler_ready,retire_active;
    wire [3:0] local_ready, local_retire, local_fault;
    wire [9:0] local_index [0:3];
    wire [15:0] local_epoch [0:3], local_position [0:3];
    wire [31:0] local_bytes_in [0:3], local_bytes_out [0:3];
    wire [3:0] local_mem_valid, local_mem_write, local_rsp_ready;
    wire [31:0] local_mem_addr [0:3];
    wire [127:0] local_mem_wdata [0:3];

    assign cmd_valid=scheduler_valid && !local_route;
    assign scheduler_ready=local_route ? local_ready[active] : cmd_ready;
    assign external_retire_ready=retire_active && !local_route;

    wire pair_active,pair_rewind,context_one,kv_commit_one,pair_clear,commit_done,commit_fault;
    wire [31:0] kv_base;
    wire [15:0] pair_first_position;
    wire line_allowed;
    wire [31:0] mem_addr;
    gemma_decoder #(.DECK_FILE(DECK_FILE)) scheduler(
        .line_probe_addr(mem_addr), .line_contained(line_allowed),
        .cmd_valid(scheduler_valid), .cmd_ready(scheduler_ready),
        .retire_valid(local_route ? local_retire[active] : external_retire_valid),
        .retire_ready(retire_active),
        .retire_quiescent(local_route ? 1'b1 : external_retire_quiescent),
        .retire_fault(local_route ? local_fault[active] : external_retire_fault),
        .retire_epoch(local_route ? local_epoch[active] : external_retire_epoch),
        .retire_position(local_route ? local_position[active] : external_retire_position),
        .retire_index(local_route ? local_index[active] : external_retire_index),
        .retire_read_bytes(local_route ? local_bytes_in[active] : external_retire_read_bytes),
        .retire_write_bytes(local_route ? local_bytes_out[active] : external_retire_write_bytes),
        .retire_token_id(external_retire_token_id), .*
    );
    wire mem_valid=local_route && local_mem_valid[active];
    wire mem_write=local_mem_write[active];
    assign mem_addr=local_mem_addr[active];
    wire [127:0] mem_wdata=local_mem_wdata[active];
    wire rsp_ready=local_route && local_rsp_ready[active];
    wire mem_ready,rsp_valid,rsp_error;
    wire [127:0] rsp_data;

    gemma_move_endpoint movement(.pair_rewind,.rewind_position(pair_first_position),.rewind_base(kv_base),
        .cmd_valid(scheduler_valid && local_select[0]), .cmd_ready(local_ready[0]),
        .retire_valid(local_retire[0]), .retire_ready(retire_active && local_select[0]),
        .retire_fault(local_fault[0]), .retire_index(local_index[0]),
        .retire_epoch(local_epoch[0]), .retire_position(local_position[0]),
        .retire_read_bytes(local_bytes_in[0]), .retire_write_bytes(local_bytes_out[0]),
        .mem_valid(local_mem_valid[0]), .mem_ready(mem_ready && local_select[0]),
        .mem_write(local_mem_write[0]), .mem_addr(local_mem_addr[0]), .mem_wdata(local_mem_wdata[0]),
        .rsp_valid(rsp_valid && local_select[0]), .rsp_ready(local_rsp_ready[0]), .*
    );
    gemma_vector_endpoint vector_memory(
        .cmd_valid(scheduler_valid && local_select[1]), .cmd_ready(local_ready[1]),
        .retire_valid(local_retire[1]), .retire_ready(retire_active && local_select[1]),
        .retire_fault(local_fault[1]), .retire_index(local_index[1]),
        .retire_epoch(local_epoch[1]), .retire_position(local_position[1]),
        .retire_read_bytes(local_bytes_in[1]), .retire_write_bytes(local_bytes_out[1]),
        .mem_valid(local_mem_valid[1]), .mem_ready(mem_ready && local_select[1]),
        .mem_write(local_mem_write[1]), .mem_addr(local_mem_addr[1]), .mem_wdata(local_mem_wdata[1]),
        .rsp_valid(rsp_valid && local_select[1]), .rsp_ready(local_rsp_ready[1]), .*
    );
    gemma_format_endpoint format_memory(
        .cmd_valid(scheduler_valid && local_select[2]), .cmd_ready(local_ready[2]),
        .retire_valid(local_retire[2]), .retire_ready(retire_active && local_select[2]),
        .retire_fault(local_fault[2]), .retire_index(local_index[2]),
        .retire_epoch(local_epoch[2]), .retire_position(local_position[2]),
        .retire_read_bytes(local_bytes_in[2]), .retire_write_bytes(local_bytes_out[2]),
        .mem_valid(local_mem_valid[2]), .mem_ready(mem_ready && local_select[2]),
        .mem_write(local_mem_write[2]), .mem_addr(local_mem_addr[2]), .mem_wdata(local_mem_wdata[2]),
        .rsp_valid(rsp_valid && local_select[2]), .rsp_ready(local_rsp_ready[2]), .*
    );
    gemma_attention_endpoint attention(
        .bram_grant(1'b1),
        .cmd_valid(scheduler_valid && local_select[3]), .cmd_ready(local_ready[3]),
        .retire_valid(local_retire[3]), .retire_ready(retire_active && local_select[3]),
        .retire_fault(local_fault[3]), .retire_index(local_index[3]),
        .retire_epoch(local_epoch[3]), .retire_position(local_position[3]),
        .retire_read_bytes(local_bytes_in[3]), .retire_write_bytes(local_bytes_out[3]),
        .mem_valid(local_mem_valid[3]), .mem_ready(mem_ready && local_select[3]),
        .mem_write(local_mem_write[3]), .mem_addr(local_mem_addr[3]), .mem_wdata(local_mem_wdata[3]),
        .rsp_valid(rsp_valid && local_select[3]), .rsp_ready(local_rsp_ready[3]), .*
    );
    assign local_memory_idle=mem_ready;
    // Every foreign PL writer runs under another serialized descriptor. The
    // host owns DMA memory only when no command is active. Never retain a
    // line across the retirement edge, including a failed command.
    wire line_flush = !retire_active || !local_route || local_retire[active];
    wire bus_req,bus_wr,bus_ready,bus_valid,bus_error,bus_accept;
    wire [31:0] bus_addr;
    wire [127:0] bus_wdata,bus_rdata;
    gemma_pair_kv overlay(.clk,.resetn,.clear(pair_clear),.pair_active,.context_one,.op(cmd_op),.layer(cmd_layer),
        .first_position(pair_first_position),.kv_base,.commit(kv_commit),.commit_one(kv_commit_one),.commit_done,.commit_fault,
        .req(mem_valid),.wr(mem_write),.addr(mem_addr),.wdata(mem_wdata),.ready(mem_ready),.valid(rsp_valid),
        .error(rsp_error),.rdata(rsp_data),.accept(rsp_ready),.mem_valid(bus_req),.mem_write(bus_wr),.mem_addr(bus_addr),
        .mem_wdata(bus_wdata),.mem_ready(bus_ready),.rsp_valid(bus_valid),.rsp_error(bus_error),.rsp_data(bus_rdata),.rsp_ready(bus_accept));
    gemma_tensor_axi #(.READ_LINES(READ_LINES)) transport(.reset(!resetn),.mem_valid(bus_req),.mem_write(bus_wr),.mem_addr(bus_addr),.mem_wdata(bus_wdata),
        .mem_ready(bus_ready),.rsp_valid(bus_valid),.rsp_error(bus_error),.rsp_data(bus_rdata),.rsp_ready(bus_accept), .*);
endmodule
`default_nettype wire
