`timescale 1ns/1ps
module observed_decoder #(parameter DECK_FILE = "deck.hex", parameter READ_LINES=1) (
    input wire clk, resetn, head_clk, head_resetn,
    input wire [15:0] s_axi_awaddr, input wire [2:0] s_axi_awprot,
    input wire s_axi_awvalid, output wire s_axi_awready,
    input wire [31:0] s_axi_wdata, input wire [3:0] s_axi_wstrb,
    input wire s_axi_wvalid, output wire s_axi_wready,
    output wire [1:0] s_axi_bresp, output wire s_axi_bvalid, input wire s_axi_bready,
    input wire [15:0] s_axi_araddr, input wire [2:0] s_axi_arprot,
    input wire s_axi_arvalid, output wire s_axi_arready,
    output wire [31:0] s_axi_rdata, output wire [1:0] s_axi_rresp,
    output wire s_axi_rvalid, input wire s_axi_rready,
    output wire [127:0] m_axi_araddr,
    output wire [31:0] m_axi_arlen,
    output wire [11:0] m_axi_arsize,
    output wire [7:0] m_axi_arburst,
    output wire [3:0] m_axi_arvalid,
    output wire [3:0] m_axi_rready,
    input wire [3:0] m_axi_arready,
    input wire [3:0] m_axi_rvalid,
    input wire [511:0] m_axi_rdata,
    input wire [7:0] m_axi_rresp,
    input wire [3:0] m_axi_rlast,
    output wire [127:0] m_axi_awaddr,
    output wire [31:0] m_axi_awlen,
    output wire [11:0] m_axi_awsize,
    output wire [7:0] m_axi_awburst,
    output wire [3:0] m_axi_awvalid,
    output wire [511:0] m_axi_wdata,
    output wire [63:0] m_axi_wstrb,
    output wire [3:0] m_axi_wlast,
    output wire [3:0] m_axi_wvalid,
    output wire [3:0] m_axi_bready,
    input wire [3:0] m_axi_awready,
    input wire [3:0] m_axi_wready,
    input wire [3:0] m_axi_bvalid,
    input wire [7:0] m_axi_bresp,
    output wire observed_issue, observed_retire, observed_fault, observed_quiescent,
    output wire [15:0] observed_epoch, observed_position,
    output wire [9:0] observed_index,
    output wire [31:0] observed_read_bytes, observed_write_bytes,
    output wire [7:0] cmd_op, cmd_layer, cmd_head,
    output wire [9:0] cmd_index,
    output wire [15:0] cmd_epoch, cmd_position, cmd_first_key, cmd_visible_keys,
    output wire [17:0] cmd_token_id,
    output wire [31:0] cmd_width, cmd_rows, cmd_src0, cmd_src1, cmd_src2, cmd_dst, cmd_read_bytes, cmd_write_bytes,
    output wire [0:0] local_route,
    output wire [0:0] local_request,
    output wire [0:0] local_write,
    output wire [31:0] local_address,
    output wire [127:0] local_wdata,
    output wire [0:0] local_response,
    output wire [0:0] local_error,
    output wire [127:0] local_rdata
);
    gemma_decoder_kv260 #(.DECK_FILE(DECK_FILE)) dut(.*);
    assign observed_issue=dut.system.scheduler.cmd_valid && dut.system.scheduler.cmd_ready;
    assign observed_retire=dut.system.scheduler.retire_valid && dut.system.scheduler.retire_ready;
    assign observed_fault=dut.system.scheduler.retire_fault;
    assign observed_quiescent=dut.system.scheduler.retire_quiescent;
    assign observed_epoch=dut.system.scheduler.retire_epoch;
    assign observed_position=dut.system.scheduler.retire_position;
    assign observed_index=dut.system.scheduler.retire_index;
    assign observed_read_bytes=dut.system.scheduler.retire_read_bytes;
    assign observed_write_bytes=dut.system.scheduler.retire_write_bytes;
    assign cmd_op=dut.cmd_op;
    assign cmd_layer=dut.cmd_layer;
    assign cmd_head=dut.cmd_head;
    assign cmd_index=dut.cmd_index;
    assign cmd_epoch=dut.cmd_epoch;
    assign cmd_position=dut.cmd_position;
    assign cmd_first_key=dut.cmd_first_key;
    assign cmd_visible_keys=dut.cmd_visible_keys;
    assign cmd_token_id=dut.cmd_token_id;
    assign cmd_width=dut.cmd_width;
    assign cmd_rows=dut.cmd_rows;
    assign cmd_src0=dut.cmd_src0;
    assign cmd_src1=dut.cmd_src1;
    assign cmd_src2=dut.cmd_src2;
    assign cmd_dst=dut.cmd_dst;
    assign cmd_read_bytes=dut.cmd_read_bytes;
    assign cmd_write_bytes=dut.cmd_write_bytes;
    assign local_route=dut.system.local_route;
    assign local_request=dut.system.mem_valid && dut.system.mem_ready;
    assign local_write=dut.system.mem_write;
    assign local_address=dut.system.mem_addr;
    assign local_wdata=dut.system.mem_wdata;
    assign local_response=dut.system.rsp_valid && dut.system.rsp_ready;
    assign local_error=dut.system.rsp_error;
    assign local_rdata=dut.system.rsp_data;

endmodule
