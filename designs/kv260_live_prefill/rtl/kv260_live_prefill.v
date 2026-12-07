`timescale 1ns/1ps
`default_nettype none
module kv260_live_prefill #(
    parameter integer ENABLE_FUSED_FFN = 0,
    parameter integer RESULTS_IN_URAM = 0,
    parameter integer DECODE_ONLY = 0,
    parameter integer ENABLE_EXACT_Q8 = 0,
    parameter integer ENABLE_EXACT_FFN = 0
) (
    (* X_INTERFACE_INFO="xilinx.com:signal:clock:1.0 clk CLK", X_INTERFACE_PARAMETER="XIL_INTERFACENAME clk, ASSOCIATED_BUSIF S_AXI:M_AXI, ASSOCIATED_RESET resetn" *)
    input wire clk,
    (* X_INTERFACE_INFO="xilinx.com:signal:reset:1.0 resetn RST", X_INTERFACE_PARAMETER="XIL_INTERFACENAME resetn, POLARITY ACTIVE_LOW" *)
    input wire resetn,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME S_AXI, PROTOCOL AXI4LITE, DATA_WIDTH 32, ADDR_WIDTH 19, READ_WRITE_MODE READ_WRITE" *)
    input wire [18:0] s_axi_awaddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWPROT" *)
    input wire [2:0] s_axi_awprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWVALID" *)
    input wire s_axi_awvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWREADY" *)
    output wire s_axi_awready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WDATA" *)
    input wire [31:0] s_axi_wdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WSTRB" *)
    input wire [3:0] s_axi_wstrb,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WVALID" *)
    input wire s_axi_wvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WREADY" *)
    output wire s_axi_wready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BRESP" *)
    output reg [1:0] s_axi_bresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BVALID" *)
    output reg s_axi_bvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BREADY" *)
    input wire s_axi_bready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARADDR" *)
    input wire [18:0] s_axi_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARPROT" *)
    input wire [2:0] s_axi_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARVALID" *)
    input wire s_axi_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARREADY" *)
    output wire s_axi_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RDATA" *)
    output reg [31:0] s_axi_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RRESP" *)
    output reg [1:0] s_axi_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RVALID" *)
    output reg s_axi_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RREADY" *)
    input wire s_axi_rready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME M_AXI, PROTOCOL AXI4, DATA_WIDTH 128, ADDR_WIDTH 32, READ_WRITE_MODE READ_WRITE, ARUSER_WIDTH 1, MAX_BURST_LENGTH 16" *)
    output wire [31:0] m_axi_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARLEN" *)
    output wire [7:0] m_axi_arlen,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARSIZE" *)
    output wire [2:0] m_axi_arsize,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARBURST" *)
    output wire [1:0] m_axi_arburst,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARVALID" *)
    output wire m_axi_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARREADY" *)
    input wire m_axi_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI RDATA" *)
    input wire [127:0] m_axi_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI RRESP" *)
    input wire [1:0] m_axi_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI RLAST" *)
    input wire m_axi_rlast,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI RVALID" *)
    input wire m_axi_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI RREADY" *)
    output wire m_axi_rready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARPROT" *)
    output wire [2:0] m_axi_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARCACHE" *)
    output wire [3:0] m_axi_arcache,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARUSER" *)
    output wire m_axi_aruser,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARLOCK" *)
    output wire m_axi_arlock,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARQOS" *)
    output wire [3:0] m_axi_arqos,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI AWADDR" *)
    output wire [31:0] m_axi_awaddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI AWLEN" *)
    output wire [7:0] m_axi_awlen,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI AWSIZE" *)
    output wire [2:0] m_axi_awsize,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI AWBURST" *)
    output wire [1:0] m_axi_awburst,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI AWVALID" *)
    output wire m_axi_awvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI AWREADY" *)
    input wire m_axi_awready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI AWPROT" *)
    output wire [2:0] m_axi_awprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI AWCACHE" *)
    output wire [3:0] m_axi_awcache,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI AWLOCK" *)
    output wire m_axi_awlock,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI AWQOS" *)
    output wire [3:0] m_axi_awqos,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI WDATA" *)
    output wire [127:0] m_axi_wdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI WSTRB" *)
    output wire [15:0] m_axi_wstrb,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI WLAST" *)
    output wire m_axi_wlast,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI WVALID" *)
    output wire m_axi_wvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI WREADY" *)
    input wire m_axi_wready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI BVALID" *)
    input wire m_axi_bvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI BREADY" *)
    output wire m_axi_bready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI BRESP" *)
    input wire [1:0] m_axi_bresp
);
    localparam integer MAX_JOB_ROWS  = DECODE_ONLY != 0 ? 1024 : 4096;
    localparam integer MAX_JOB_BATCH = DECODE_ONLY != 0 ? 1 : 8;
    localparam integer TOKEN_LANES   = DECODE_ONLY != 0 ? 1 : 4;
    localparam integer RESULT_ADDR_W = DECODE_ONLY != 0 ? 10 : 13;
    localparam [31:0]  WORKER_LIMITS = (MAX_JOB_ROWS << 8) | MAX_JOB_BATCH;
    localparam [1:0] OKAY = 2'b00, SLVERR = 2'b10;
    localparam [2:0] IDLE = 0, CLEAR = 1, LAUNCH = 2, RUN = 3, WRITEBACK = 4;
    reg [2:0] state;
    wire busy = state != IDLE;
    reg done, error;

    reg [31:0] base_addr, length, rows, batch, config_blocks;
    reg [31:0] weight_base_addr;
    reg config_split, job_exact;
    reg [1:0] operation;
    wire config_fused = operation == 2'd1;
    wire config_exact_row = operation == 2'd2;
    wire config_exact_ffn = operation == 2'd3;
    wire config_exact = config_exact_row || config_exact_ffn;
    wire config_q40 = operation == 2'd0;
    localparam [23:0] FFN_WEIGHT_BYTES = 24'd4177920;
    reg reading_weights, launch_weights;
    reg [11:0] config_row_bytes;
    reg [7:0] config_act_row_beats;
    reg [12:0] job_rows;
    reg [3:0] job_batch;
    reg [31:0] cycles, input_bytes, observed_rows, observed_results;
    reg [31:0] act_beats, weight_beats;
    reg [1:0] arithmetic_flags;
    reg [16:0] expected_results;
    // WB-1/WB-3: START=3 additionally copies checked results to DDR.
    reg [31:0] out_addr, out_length;
    reg start_dma, job_dma, wb_start;

    // AXI4-Lite AW and W can arrive independently. Issue one B per pair.
    reg have_aw, have_w, sizing, validating;
    reg [18:0] saved_addr;
    reg [31:0] saved_data;
    reg [3:0] saved_strb;
    wire free_write = resetn && !s_axi_bvalid && !sizing && !validating;
    assign s_axi_awready = free_write && !have_aw;
    assign s_axi_wready = free_write && !have_w;
    wire aw_fire = s_axi_awvalid && s_axi_awready;
    wire w_fire = s_axi_wvalid && s_axi_wready;
    wire wr = (have_aw || aw_fire) && (have_w || w_fire);
    wire [18:0] wr_addr = have_aw ? saved_addr : s_axi_awaddr;
    wire [31:0] wr_data = have_w ? saved_data : s_axi_wdata;
    wire [3:0] wr_strb = have_w ? saved_strb : s_axi_wstrb;

    // Products are registered before round-up and the input length check.
    // Invalid dimensions are rejected using the full 32-bit CSR values.
    wire [11:0] next_row_bytes = {5'd0,wr_data[6:0]} * 12'd34;
    wire [11:0] next_act_slot = next_row_bytes + 12'd15;
    wire [23:0] weight_bytes = {11'd0,rows[12:0]} * {12'd0,config_row_bytes};
    reg [23:0] unaligned_weight_bytes;
    wire [23:0] padded_weight_bytes = (unaligned_weight_bytes + 24'd15) & 24'hfffff0;
    reg [11:0] expected_act_beats;
    reg [19:0] expected_weight_beats;
    reg [23:0] expected_length;
    reg [32:0] end_exclusive, activation_end, weight_end;
    wire split_input_ok = weight_base_addr[3:0] == 0 &&
                          activation_end <= 33'h080000000 && weight_end <= 33'h080000000 &&
                          (activation_end <= {1'b0,weight_base_addr} || weight_end <= {1'b0,base_addr});
    wire input_ok = rows > 0 && rows <= MAX_JOB_ROWS && batch > 0 && batch <= MAX_JOB_BATCH &&
                    config_blocks > 0 && config_blocks <= 64 &&
                    base_addr[3:0] == 0 && length == {8'd0,expected_length} &&
                    (config_split ? split_input_ok : end_exclusive <= 33'h080000000);
    // WB-1: the output length is 8*R*B; its span is rounded up to a whole
    // 16-byte beat for the bound and overlap checks.
    wire [16:0] result_count = {4'd0,rows[12:0]} * {13'd0,batch[3:0]};
    wire [16:0] even_results = (result_count + 17'd1) & 17'h1fffe;
    wire [16:0] quad_results = (result_count + 17'd3) & 17'h1fffc;
    reg [19:0] expected_out_length;
    reg [32:0] out_end_exclusive;
    wire [32:0] first_input_end = config_split ? activation_end : end_exclusive;
    wire disjoint_first = out_end_exclusive <= {1'b0,base_addr} ||
                          {1'b0,out_addr} >= first_input_end;
    wire disjoint_weight = out_end_exclusive <= {1'b0,weight_base_addr} ||
                           {1'b0,out_addr} >= weight_end;
    wire output_ok = out_addr[3:0] == 0 && out_length == {12'd0,expected_out_length} &&
                     out_end_exclusive <= 33'h080000000 &&
                     disjoint_first && (!config_split || disjoint_weight);
    wire fused_shape_ok = !(config_fused || config_exact_ffn) ||
                          (start_dma && config_blocks == 20 && rows == 640 && batch == 1);
    wire exact_shape_ok = !config_exact_row || (start_dma && batch == 1 &&
                          (config_blocks == 20 || config_blocks == 32 || config_blocks == 64));
    wire descriptor_ok = input_ok && fused_shape_ok && exact_shape_ok && (!start_dma || output_ok);
    wire accept_start = validating && descriptor_ok;

    wire dma_done, dma_fault, stream_valid, stream_ready;
    wire [127:0] stream_data;
    wire launch = state == LAUNCH;
    assign m_axi_arprot = 3'b010;
    assign m_axi_arcache = 4'b0011;
    assign m_axi_aruser = 1'b0;
    assign m_axi_arlock = 1'b0;
    assign m_axi_arqos = 4'b0000;
    wire [31:0] reader_base = reading_weights ? weight_base_addr : base_addr;
    wire [31:0] reader_length = !config_split ? length : reading_weights ?
        {8'd0,expected_weight_beats,4'd0} : {16'd0,expected_act_beats,4'd0};
    kv_hp_reader reader (
        .clk(clk), .resetn(resetn), .start(launch || launch_weights),
        .base_addr(reader_base), .length_bytes(reader_length),
        .busy(), .done(dma_done), .fault(dma_fault),
        .stream_valid(stream_valid), .stream_ready(stream_ready), .stream_data(stream_data),
        .m_axi_araddr(m_axi_araddr), .m_axi_arlen(m_axi_arlen), .m_axi_arsize(m_axi_arsize),
        .m_axi_arburst(m_axi_arburst), .m_axi_arvalid(m_axi_arvalid), .m_axi_arready(m_axi_arready),
        .m_axi_rdata(m_axi_rdata), .m_axi_rresp(m_axi_rresp), .m_axi_rlast(m_axi_rlast),
        .m_axi_rvalid(m_axi_rvalid), .m_axi_rready(m_axi_rready)
    );

    wire proj_done, proj_ready, proj_err_cfg;
    wire [3:0] proj_valid;
    wire [127:0] proj_row;
    wire [23:0] proj_token;
    wire [255:0] proj_value;
    wire [1:0] proj_flags;
    wire [31:0] proj_rows, proj_outputs, proj_act_beats, proj_weight_beats;

    wire fused_done, fused_ready, fused_valid, fused_fault;
    wire [9:0] fused_row;
    wire [63:0] fused_value;
    wire [31:0] fused_act_beats, fused_weight_beats;
    reg [31:0] fused_rows;
    reg fused_order_fault;
    wire kernel_resetn = resetn && state != CLEAR;
    wire exact_valid, exact_done;
    wire [1:0] exact_flags;
    wire [11:0] exact_pair_row;
    wire [63:0] exact_pair;
    wire [12:0] exact_rows;
    wire kernel_done = config_exact ? exact_done : config_fused ? fused_done : proj_done;
    wire kernel_ready = !config_q40 ? fused_ready : proj_ready;
    wire kernel_err_cfg = config_q40 && proj_err_cfg;
    wire [3:0] m_valid = config_exact ? {3'd0,exact_valid} : config_fused ? {3'd0,fused_valid} : proj_valid;
    wire [127:0] m_row_index = config_exact ? {116'd0,exact_pair_row} : config_fused ? {118'd0,fused_row} : proj_row;
    wire [23:0] m_tok_index = config_exact ? 24'd0 : config_fused ? 24'd0 : proj_token;
    wire [255:0] m_value = config_exact ? {192'd0,exact_pair} : config_fused ? {192'd0,fused_value} : proj_value;
    wire [1:0] flags = config_exact ? exact_flags : config_fused ? {fused_order_fault,fused_fault} : proj_flags;
    wire [31:0] core_rows = config_exact ? {19'd0,exact_rows} : config_fused ? fused_rows : proj_rows;
    wire [31:0] core_outputs = config_exact ? {19'd0,exact_rows} : config_fused ? fused_rows : proj_outputs;
    wire [31:0] core_act_beats = !config_q40 ? fused_act_beats : proj_act_beats;
    wire [31:0] core_weight_beats = !config_q40 ? fused_weight_beats : proj_weight_beats;

    reg kernel_finished, reader_finished;
    // An unexpectedly early kernel termination still allows the reader to
    // drain safely. Count only beats actually delivered to the kernel.
    wire feed = state == RUN && !kernel_done && !kernel_finished;
    assign stream_ready = feed ? kernel_ready : 1'b1;
    wire delivered = feed && stream_valid && kernel_ready;
    prefill_ws_proj #(.MAX_BATCH(MAX_JOB_BATCH),.TOK_LANES(TOKEN_LANES)) projection (
        .clk(clk), .resetn(kernel_resetn), .start(launch && config_q40),
        .batch_len({2'b00,job_batch}), .rows({19'd0,job_rows}), .row_base(32'd0),
        .blocks(config_blocks[6:0]), .activation_row_beats(config_act_row_beats),
        .total_weight_beats(expected_weight_beats),
        .s_valid(feed && config_q40 && stream_valid), .s_ready(proj_ready), .s_data(stream_data),
        .busy(), .done(proj_done), .err_cfg(proj_err_cfg),
        .m_valid(proj_valid[TOKEN_LANES-1:0]), .m_row_index(proj_row[TOKEN_LANES*32-1:0]),
        .m_tok_index(proj_token[TOKEN_LANES*6-1:0]),
        .m_value(proj_value[TOKEN_LANES*64-1:0]), .flags(proj_flags), .rows_done(proj_rows), .outputs_emitted(proj_outputs),
        .beats_in(), .act_beats_in(proj_act_beats), .weight_beats_in(proj_weight_beats),
        .busy_cycles(), .stall_source_cycles(), .stall_wbuf_backpressure_cycles(), .compute_active_cycles()
    );

    generate if (DECODE_ONLY != 0) begin : unused_projection_lanes
        assign proj_valid[3:1] = 0;
        assign proj_row[127:32] = 0;
        assign proj_token[23:6] = 0;
        assign proj_value[255:64] = 0;
    end endgenerate

    wire block_valid, fused_block_ready, exact_block_ready;
    wire [271:0] block_data;
    generate if (ENABLE_FUSED_FFN != 0 || ENABLE_EXACT_Q8 != 0 || ENABLE_EXACT_FFN != 0) begin : q8_unpacker
        pfl_fused_input gearbox(
            .clk(clk), .resetn(kernel_resetn), .start(launch && !config_q40),
            .blocks_per_activation(config_blocks[6:0]), .beats_per_activation(config_act_row_beats),
            .beat_valid(feed && !config_q40 && stream_valid), .beat_ready(fused_ready),
            .beat_data(stream_data), .block_valid(block_valid),
            .block_ready(config_exact ? exact_block_ready : fused_block_ready),
            .block_data(block_data), .activation_beats(fused_act_beats), .weight_beats(fused_weight_beats)
        );
    end else begin
        assign block_valid = 0;
        assign block_data = 0;
        assign fused_ready = 0;
        assign fused_act_beats = 0;
        assign fused_weight_beats = 0;
    end endgenerate

    generate if (ENABLE_EXACT_FFN != 0) begin : native_ffn
        // One row engine and activation store serve both optional native opcodes.
        wire valid, fault;
        wire [11:0] row;
        wire [31:0] value;
        reg [31:0] low;
        reg [12:0] count;
        reg order_fault;
        gemma_exact_ffn #(.ENABLE_PROJECTION(ENABLE_EXACT_Q8)) engine(
            .clk(clk),.resetn(kernel_resetn),.start(launch && config_exact),
            .projection_only(config_exact_row),.projection_blocks(config_blocks[6:0]),.projection_rows(job_rows),
            .s_valid(block_valid && config_exact),.s_ready(exact_block_ready),.s_block(block_data),
            .busy(),.done(exact_done),.fault(fault),.m_valid(valid),.m_ready(1'b1),
            .m_row(row),.m_f32(value),.bridge_valid(),.bridge_block()
        );
        assign exact_valid=valid && (row[0] || {1'b0,row}+13'd1==job_rows);
        assign exact_pair_row={1'b0,row[11:1]};
        assign exact_pair=row[0] ? {value,low} : {32'd0,value};
        assign exact_rows=count;
        assign exact_flags={order_fault,fault};
        always @(posedge clk) begin
            if (!kernel_resetn || launch) begin count<=0; order_fault<=0; end
            else if (valid) begin
                count<=count+1'b1;
                if ({1'b0,row}!=count) order_fault<=1;
                if (!row[0]) low<=value;
            end
        end
    end else if (ENABLE_EXACT_Q8 != 0) begin : exact
        assign exact_flags=0;
        pfl_exact_rows engine(
            .clk(clk),.resetn(kernel_resetn),.start(launch && config_exact),
            .blocks(config_blocks[6:0]),.rows(job_rows),
            .block_valid(block_valid && config_exact),.block_ready(exact_block_ready),.block_data(block_data),
            .packed_valid(exact_valid),.packed_row(exact_pair_row),.packed_bits(exact_pair),
            .completed_rows(exact_rows),.done(exact_done)
        );
    end else begin
        assign exact_flags=0;
        assign exact_valid=0;
        assign exact_done=0;
        assign exact_block_ready=0;
        assign exact_rows=0;
        assign exact_pair_row=0;
        assign exact_pair=0;
    end endgenerate

    generate if (ENABLE_FUSED_FFN != 0) begin : ffn
        wire fused_start = launch && config_fused;
        gemma_fused_ffn #(.COMPACT_ROM(1)) engine(
            .clk(clk), .resetn(kernel_resetn), .start(fused_start),
            .s_valid(block_valid && config_fused), .s_ready(fused_block_ready), .s_block(block_data),
            .busy(), .done(fused_done), .fault(fused_fault),
            .m_valid(fused_valid), .m_row(fused_row), .m_q40(fused_value),
            .bridge_valid(), .bridge_block()
        );
    end else begin : no_ffn
        assign fused_done = 0;
        assign fused_block_ready = 0;
        assign fused_valid = 0;
        assign fused_fault = 0;
        assign fused_row = 0;
        assign fused_value = 0;
    end endgenerate

    always @(posedge clk) begin
        if (!kernel_resetn) begin
            fused_rows <= 0;
            fused_order_fault <= 0;
        end else if (fused_valid) begin
            if ({22'd0,fused_row} != fused_rows) fused_order_fault <= 1;
            fused_rows <= fused_rows + 1'b1;
        end
    end

    // PFL-4. The engine's physical lane is token modulo four. Token bit 2
    // selects the other row group in that lane's 8192 x 64 result RAM.
    wire [11:0] rd_row = s_axi_araddr[17:6];
    wire [2:0] rd_token = s_axi_araddr[5:3];
    wire [12:0] rd_location = {rd_row, rd_token[2]};
    wire result_allowed = s_axi_araddr[18] && s_axi_araddr[1:0] == 0 &&
                          done && !job_exact && !error && !busy && !accept_start &&
                          {1'b0,rd_row} < job_rows && {1'b0,rd_token} < job_batch;
    // The writer shares the banks' single read port. MMIO result reads are
    // refused while busy, so the two users never overlap.
    wire wb_active = state == WRITEBACK;
    wire wb_rd_en, wb_done, wb_error;
    wire [11:0] wb_row;
    wire [2:0] wb_token;
    wire [31:0] wb_bytes, wb_responses;
    wire [12:0] multi_bank_addr = wb_active ? {wb_row, wb_token[2]} : rd_location;
    wire [12:0] single_bank_addr = wb_active ? {1'b0,wb_row} : {1'b0,rd_row};
    wire [12:0] bank_rd_addr = DECODE_ONLY != 0 ? single_bank_addr : multi_bank_addr;
    reg ram_pending;
    reg [1:0] selected_lane;
    reg selected_high;
    assign s_axi_arready = resetn && !s_axi_rvalid && !ram_pending;
    wire read_request = s_axi_arvalid && s_axi_arready;
    wire read_ram = read_request && result_allowed;
    wire [63:0] bank_q [0:3];
    localparam RESULT_MEMORY_STYLE = RESULTS_IN_URAM ? "ultra" : "block";
    genvar lane;
    generate for (lane=0; lane<4; lane=lane+1) begin : results
        if (lane < TOKEN_LANES) begin : active_bank
            (* ram_style = RESULT_MEMORY_STYLE *) reg [63:0] ram [0:(1 << RESULT_ADDR_W)-1];
            reg [63:0] q;
            wire [11:0] output_row = m_row_index[lane*32 +: 12];
            wire [12:0] write_addr = DECODE_ONLY != 0 ?
                {1'b0,output_row} : {output_row,m_tok_index[lane*6+2]};
            always @(posedge clk) begin
                if (state == RUN && m_valid[lane])
                    ram[write_addr[RESULT_ADDR_W-1:0]] <= m_value[lane*64 +: 64];
                if (read_ram || wb_rd_en)
                    q <= ram[bank_rd_addr[RESULT_ADDR_W-1:0]];
            end
            assign bank_q[lane] = q;
        end else begin : unused_bank
            assign bank_q[lane] = 0;
        end
    end endgenerate

    wire [63:0] result_word = bank_q[selected_lane];

    assign m_axi_awsize = 3'b100;
    assign m_axi_awburst = 2'b01;
    assign m_axi_awprot = 3'b010;
    assign m_axi_awcache = 4'b0011;
    assign m_axi_awlock = 1'b0;
    assign m_axi_awqos = 4'b0000;
    wire [16:0] pair_count = (expected_results + 1'b1) >> 1;
    pfl_result_dma writer (
        .clk(clk), .resetn(resetn), .clear(accept_start), .start(wb_start),
        .base_addr(out_addr), .total_results(job_exact ? pair_count[15:0] : expected_results[15:0]),
        .last_word_4bytes(job_exact && expected_results[0]), .batch(job_batch),
        .done(wb_done), .error(wb_error), .bytes_written(wb_bytes), .responses(wb_responses),
        .rd_en(wb_rd_en), .rd_row(wb_row), .rd_token(wb_token), .rd_data(result_word),
        .m_axi_awaddr(m_axi_awaddr), .m_axi_awlen(m_axi_awlen), .m_axi_awvalid(m_axi_awvalid),
        .m_axi_awready(m_axi_awready), .m_axi_wdata(m_axi_wdata), .m_axi_wstrb(m_axi_wstrb),
        .m_axi_wlast(m_axi_wlast), .m_axi_wvalid(m_axi_wvalid), .m_axi_wready(m_axi_wready),
        .m_axi_bresp(m_axi_bresp), .m_axi_bvalid(m_axi_bvalid), .m_axi_bready(m_axi_bready)
    );

    wire compute_error = kernel_err_cfg || (|(arithmetic_flags | flags)) ||
                         input_bytes != length || core_rows != rows ||
                         core_outputs != {15'd0,expected_results} ||
                         core_act_beats != {20'd0,expected_act_beats} ||
                         core_weight_beats != {12'd0,expected_weight_beats};

    always @(posedge clk) begin
        if (!resetn) begin
            state <= IDLE;
            done <= 0;
            error <= 0;
            base_addr <= 0;
            length <= 0;
            rows <= 0;
            batch <= 0;
            config_blocks <= 32'd20;
            weight_base_addr <= 0;
            config_split <= 0;
            operation <= 0;
            job_exact <= 0;
            reading_weights <= 0;
            launch_weights <= 0;
            config_row_bytes <= 12'd680;
            config_act_row_beats <= 8'd43;
            out_addr <= 0;
            out_length <= 0;
            start_dma <= 0;
            job_dma <= 0;
            wb_start <= 0;
            job_rows <= 0;
            job_batch <= 0;
            have_aw <= 0;
            have_w <= 0;
            sizing <= 0;
            validating <= 0;
            kernel_finished <= 0;
            reader_finished <= 0;
            cycles <= 0;
            input_bytes <= 0;
            observed_rows <= 0;
            observed_results <= 0;
            act_beats <= 0;
            weight_beats <= 0;
            arithmetic_flags <= 0;
            s_axi_bvalid <= 0;
            s_axi_bresp <= OKAY;
            s_axi_rvalid <= 0;
            s_axi_rresp <= OKAY;
            s_axi_rdata <= 0;
            ram_pending <= 0;
        end else begin
            wb_start <= 0;
            launch_weights <= 0;
            if (wb_rd_en) selected_lane <= wb_token[1:0];
            if (s_axi_bvalid && s_axi_bready) s_axi_bvalid <= 0;
            if (aw_fire) begin saved_addr <= s_axi_awaddr; have_aw <= 1; end
            if (w_fire) begin saved_data <= s_axi_wdata; saved_strb <= s_axi_wstrb; have_w <= 1; end
            if (wr) begin
                have_aw <= 0;
                have_w <= 0;
                s_axi_bvalid <= 1;
                s_axi_bresp <= SLVERR;
                if (!busy && wr_strb == 4'hf) begin
                    case (wr_addr)
                        'h04: if (wr_data == 1 || wr_data == 3) begin
                            sizing <= 1;
                            start_dma <= wr_data[1];
                            expected_out_length <= config_exact ? {1'b0,result_count,2'd0} : {result_count,3'd0};
                            out_end_exclusive <= {1'b0,out_addr} + (config_exact ? {14'd0,quad_results,2'd0} : {13'd0,even_results,3'd0});
                            s_axi_bvalid <= 0;
                            unaligned_weight_bytes <= (config_fused || config_exact_ffn) ? FFN_WEIGHT_BYTES : weight_bytes;
                            expected_act_beats <= {8'd0,batch[3:0]} * {4'd0,config_act_row_beats};
                            end_exclusive <= {1'b0,base_addr} + {1'b0,length};
                        end
                        'h0c: begin base_addr <= wr_data; s_axi_bresp <= OKAY; end
                        'h10: begin length <= wr_data;    s_axi_bresp <= OKAY; end
                        'h14: begin rows <= wr_data;      s_axi_bresp <= OKAY; end
                        'h18: begin batch <= wr_data;     s_axi_bresp <= OKAY; end
                        'h3c: begin out_addr <= wr_data;   s_axi_bresp <= OKAY; end
                        'h40: begin out_length <= wr_data; s_axi_bresp <= OKAY; end
                        'h54: begin
                            config_blocks <= wr_data;
                            config_row_bytes <= next_row_bytes;
                            config_act_row_beats <= next_act_slot[11:4];
                            s_axi_bresp <= OKAY;
                        end
                        'h5c: if (wr_data == 0 || (ENABLE_FUSED_FFN != 0 && wr_data == 1) ||
                                  (ENABLE_EXACT_Q8 != 0 && wr_data == 2) ||
                                  (ENABLE_EXACT_FFN != 0 && wr_data == 3)) begin
                            operation <= wr_data[1:0];
                            s_axi_bresp <= OKAY;
                        end
                        'h64: begin weight_base_addr <= wr_data; s_axi_bresp <= OKAY; end
                        'h68: if (wr_data <= 1) begin config_split <= wr_data[0]; s_axi_bresp <= OKAY; end
                        default: s_axi_bresp <= SLVERR;
                    endcase
                end
            end
            if (sizing) begin
                sizing <= 0;
                validating <= 1;
                expected_length <= padded_weight_bytes + {8'd0,expected_act_beats,4'd0};
                expected_weight_beats <= padded_weight_bytes[23:4];
                activation_end <= {1'b0,base_addr} + {17'd0,expected_act_beats,4'd0};
                weight_end <= {1'b0,weight_base_addr} + {9'd0,padded_weight_bytes};
            end
            if (validating) begin
                validating <= 0;
                s_axi_bvalid <= 1;
                s_axi_bresp <= descriptor_ok ? OKAY : SLVERR;
                if (descriptor_ok) begin
                    state <= CLEAR;
                    job_dma <= start_dma;
                    job_exact <= config_exact;
                    job_rows <= rows[12:0];
                    job_batch <= batch[3:0];
                    expected_results <= result_count;
                    done <= 0;
                    error <= 0;
                    kernel_finished <= 0;
                    reader_finished <= 0;
                    reading_weights <= 0;
                    cycles <= 0;
                    input_bytes <= 0;
                    observed_rows <= 0;
                    observed_results <= 0;
                    act_beats <= 0;
                    weight_beats <= 0;
                    arithmetic_flags <= 0;
                end
            end
            if (busy) cycles <= cycles + 1'b1;
            case (state)
                CLEAR: state <= LAUNCH;
                LAUNCH: state <= RUN;
                RUN: begin
                    if (delivered) input_bytes <= input_bytes + 16;
                    observed_rows <= core_rows;
                    observed_results <= core_outputs;
                    act_beats <= core_act_beats;
                    weight_beats <= core_weight_beats;
                    arithmetic_flags <= arithmetic_flags | flags;
                    if (kernel_done) kernel_finished <= 1;
                    if (dma_done && !dma_fault) begin
                        if (config_split && !reading_weights) begin
                            reading_weights <= 1;
                            launch_weights <= 1;
                        end else begin
                            reader_finished <= 1;
                        end
                    end
                    // The AXI reader reports a fault only after all read
                    // requests have drained. The kernel can be starved then:
                    // its remaining operands will never arrive.
                    if (dma_done && dma_fault) begin
                        state <= IDLE;
                        done <= 1;
                        error <= 1;
                    end else if (reader_finished && kernel_finished) begin
                        // Both terminal pulses were sampled on prior clocks,
                        // including the last output write and counter update.
                        if (job_dma && !compute_error) begin
                            state <= WRITEBACK;
                            wb_start <= 1;
                        end else begin
                            state <= IDLE;
                            done <= 1;
                            error <= compute_error;
                        end
                    end
                end
                WRITEBACK: if (wb_done) begin
                    state <= IDLE;
                    done <= 1;
                    error <= wb_error || wb_bytes != out_length;
                end
                default: ;
            endcase

            if (s_axi_rvalid && s_axi_rready) s_axi_rvalid <= 0;
            if (read_request) begin
                s_axi_rresp <= OKAY;
                if (result_allowed) begin
                    selected_lane <= rd_token[1:0];
                    selected_high <= s_axi_araddr[2];
                    ram_pending <= 1;
                end else begin
                    s_axi_rvalid <= 1;
                    case (s_axi_araddr)
                        'h00: s_axi_rdata <= 32'h50464c31;
                        'h08: s_axi_rdata <= {29'd0,error,done,busy};
                        'h0c: s_axi_rdata <= base_addr;
                        'h10: s_axi_rdata <= length;
                        'h14: s_axi_rdata <= rows;
                        'h18: s_axi_rdata <= batch;
                        'h1c: s_axi_rdata <= cycles;
                        'h20: s_axi_rdata <= input_bytes;
                        'h24: s_axi_rdata <= observed_rows;
                        'h28: s_axi_rdata <= observed_results;
                        'h2c: s_axi_rdata <= {30'd0,arithmetic_flags};
                        'h30: s_axi_rdata <= act_beats;
                        'h34: s_axi_rdata <= weight_beats;
                        'h38: s_axi_rdata <= 32'h444d4101;
                        'h3c: s_axi_rdata <= out_addr;
                        'h40: s_axi_rdata <= out_length;
                        'h44: s_axi_rdata <= wb_bytes;
                        'h48: s_axi_rdata <= wb_responses;
                        'h4c: s_axi_rdata <= {31'd0,wb_error};
                        'h50: s_axi_rdata <= 32'h50524701;
                        'h54: s_axi_rdata <= config_blocks;
                        'h58: s_axi_rdata <= ENABLE_FUSED_FFN != 0 ? 32'h46555301 : 32'd0;
                        'h5c: s_axi_rdata <= {30'd0,operation};
                        'h60: s_axi_rdata <= 32'h53504e01;
                        'h64: s_axi_rdata <= weight_base_addr;
                        'h68: s_axi_rdata <= {31'd0,config_split};
                        'h6c: s_axi_rdata <= WORKER_LIMITS;
                        'h80: s_axi_rdata <= ENABLE_EXACT_FFN != 0 ? 32'h46455801 : 32'd0;
                        'h70: s_axi_rdata <= ENABLE_EXACT_Q8 != 0 ? 32'h45585001 : 32'd0;
                        default: begin s_axi_rdata <= 0; s_axi_rresp <= SLVERR; end
                    endcase
                end
            end
            if (ram_pending) begin
                ram_pending <= 0;
                s_axi_rvalid <= 1;
                s_axi_rresp <= OKAY;
                s_axi_rdata <= selected_high ? result_word[63:32] : result_word[31:0];
            end
        end
    end
endmodule
`default_nettype wire
