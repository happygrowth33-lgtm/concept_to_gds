module kv260_hp_bench (
    (* X_INTERFACE_INFO="xilinx.com:signal:clock:1.0 clk CLK", X_INTERFACE_PARAMETER="XIL_INTERFACENAME clk, ASSOCIATED_BUSIF S_AXI:M0_AXI:M1_AXI:M2_AXI:M3_AXI, ASSOCIATED_RESET resetn" *)
    input wire clk,
    (* X_INTERFACE_INFO="xilinx.com:signal:reset:1.0 resetn RST", X_INTERFACE_PARAMETER="XIL_INTERFACENAME resetn, POLARITY ACTIVE_LOW" *)
    input wire resetn,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME S_AXI, PROTOCOL AXI4LITE, DATA_WIDTH 32, ADDR_WIDTH 12, READ_WRITE_MODE READ_WRITE" *)
    input wire [11:0] s_axi_awaddr,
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
    output wire [1:0] s_axi_bresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BVALID" *)
    output wire s_axi_bvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BREADY" *)
    input wire s_axi_bready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARADDR" *)
    input wire [11:0] s_axi_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARPROT" *)
    input wire [2:0] s_axi_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARVALID" *)
    input wire s_axi_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARREADY" *)
    output wire s_axi_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RDATA" *)
    output wire [31:0] s_axi_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RRESP" *)
    output wire [1:0] s_axi_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RVALID" *)
    output wire s_axi_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RREADY" *)
    input wire s_axi_rready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI ARADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME M0_AXI, PROTOCOL AXI4, DATA_WIDTH 128, ADDR_WIDTH 32, READ_WRITE_MODE READ_ONLY, ARUSER_WIDTH 1, MAX_BURST_LENGTH 16" *)
    output wire [31:0] m0_axi_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI ARLEN" *)
    output wire [7:0] m0_axi_arlen,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI ARSIZE" *)
    output wire [2:0] m0_axi_arsize,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI ARBURST" *)
    output wire [1:0] m0_axi_arburst,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI ARVALID" *)
    output wire m0_axi_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI ARREADY" *)
    input wire m0_axi_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI RDATA" *)
    input wire [127:0] m0_axi_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI RRESP" *)
    input wire [1:0] m0_axi_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI RLAST" *)
    input wire m0_axi_rlast,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI RVALID" *)
    input wire m0_axi_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI RREADY" *)
    output wire m0_axi_rready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI ARPROT" *)
    output wire [2:0] m0_axi_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI ARCACHE" *)
    output wire [3:0] m0_axi_arcache,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI ARUSER" *)
    output wire m0_axi_aruser,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI ARLOCK" *)
    output wire m0_axi_arlock,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M0_AXI ARQOS" *)
    output wire [3:0] m0_axi_arqos,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI ARADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME M1_AXI, PROTOCOL AXI4, DATA_WIDTH 128, ADDR_WIDTH 32, READ_WRITE_MODE READ_ONLY, ARUSER_WIDTH 1, MAX_BURST_LENGTH 16" *)
    output wire [31:0] m1_axi_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI ARLEN" *)
    output wire [7:0] m1_axi_arlen,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI ARSIZE" *)
    output wire [2:0] m1_axi_arsize,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI ARBURST" *)
    output wire [1:0] m1_axi_arburst,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI ARVALID" *)
    output wire m1_axi_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI ARREADY" *)
    input wire m1_axi_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI RDATA" *)
    input wire [127:0] m1_axi_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI RRESP" *)
    input wire [1:0] m1_axi_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI RLAST" *)
    input wire m1_axi_rlast,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI RVALID" *)
    input wire m1_axi_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI RREADY" *)
    output wire m1_axi_rready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI ARPROT" *)
    output wire [2:0] m1_axi_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI ARCACHE" *)
    output wire [3:0] m1_axi_arcache,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI ARUSER" *)
    output wire m1_axi_aruser,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI ARLOCK" *)
    output wire m1_axi_arlock,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M1_AXI ARQOS" *)
    output wire [3:0] m1_axi_arqos,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI ARADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME M2_AXI, PROTOCOL AXI4, DATA_WIDTH 128, ADDR_WIDTH 32, READ_WRITE_MODE READ_ONLY, ARUSER_WIDTH 1, MAX_BURST_LENGTH 16" *)
    output wire [31:0] m2_axi_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI ARLEN" *)
    output wire [7:0] m2_axi_arlen,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI ARSIZE" *)
    output wire [2:0] m2_axi_arsize,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI ARBURST" *)
    output wire [1:0] m2_axi_arburst,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI ARVALID" *)
    output wire m2_axi_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI ARREADY" *)
    input wire m2_axi_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI RDATA" *)
    input wire [127:0] m2_axi_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI RRESP" *)
    input wire [1:0] m2_axi_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI RLAST" *)
    input wire m2_axi_rlast,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI RVALID" *)
    input wire m2_axi_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI RREADY" *)
    output wire m2_axi_rready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI ARPROT" *)
    output wire [2:0] m2_axi_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI ARCACHE" *)
    output wire [3:0] m2_axi_arcache,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI ARUSER" *)
    output wire m2_axi_aruser,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI ARLOCK" *)
    output wire m2_axi_arlock,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M2_AXI ARQOS" *)
    output wire [3:0] m2_axi_arqos,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI ARADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME M3_AXI, PROTOCOL AXI4, DATA_WIDTH 128, ADDR_WIDTH 32, READ_WRITE_MODE READ_ONLY, ARUSER_WIDTH 1, MAX_BURST_LENGTH 16" *)
    output wire [31:0] m3_axi_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI ARLEN" *)
    output wire [7:0] m3_axi_arlen,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI ARSIZE" *)
    output wire [2:0] m3_axi_arsize,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI ARBURST" *)
    output wire [1:0] m3_axi_arburst,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI ARVALID" *)
    output wire m3_axi_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI ARREADY" *)
    input wire m3_axi_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI RDATA" *)
    input wire [127:0] m3_axi_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI RRESP" *)
    input wire [1:0] m3_axi_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI RLAST" *)
    input wire m3_axi_rlast,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI RVALID" *)
    input wire m3_axi_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI RREADY" *)
    output wire m3_axi_rready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI ARPROT" *)
    output wire [2:0] m3_axi_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI ARCACHE" *)
    output wire [3:0] m3_axi_arcache,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI ARUSER" *)
    output wire m3_axi_aruser,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI ARLOCK" *)
    output wire m3_axi_arlock,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M3_AXI ARQOS" *)
    output wire [3:0] m3_axi_arqos
);

    wire start, mode_dual, head_mode;
    wire [31:0] rows;
    wire [6:0] result_word;
    reg [31:0] result_data;
    wire [31:0] base0, base1, len0, len1, base2, base3, len2, len3;
    reg busy, done, fault;
    reg [31:0] cycles;
    reg [31:0] bytes_seen [0:3];
    reg [127:0] checksum [0:3];
    function [31:0] fold(input [127:0] data);
        fold = data[31:0] ^ data[63:32] ^ data[95:64] ^ data[127:96];
    endfunction
    kv_head_control control (
        .s_axi_awaddr(s_axi_awaddr),
        .s_axi_awprot(s_axi_awprot),
        .s_axi_awvalid(s_axi_awvalid),
        .s_axi_awready(s_axi_awready),
        .s_axi_wdata(s_axi_wdata),
        .s_axi_wstrb(s_axi_wstrb),
        .s_axi_wvalid(s_axi_wvalid),
        .s_axi_wready(s_axi_wready),
        .s_axi_bresp(s_axi_bresp),
        .s_axi_bvalid(s_axi_bvalid),
        .s_axi_bready(s_axi_bready),
        .s_axi_araddr(s_axi_araddr),
        .s_axi_arprot(s_axi_arprot),
        .s_axi_arvalid(s_axi_arvalid),
        .s_axi_arready(s_axi_arready),
        .s_axi_rdata(s_axi_rdata),
        .s_axi_rresp(s_axi_rresp),
        .s_axi_rvalid(s_axi_rvalid),
        .s_axi_rready(s_axi_rready),
        .clk(clk), .resetn(resetn), .start(start), .mode_dual(mode_dual),
        .head_mode(head_mode), .rows(rows), .result_data(result_data), .result_word(result_word),
        .base0(base0), .len0(len0), .base1(base1), .len1(len1),
        .base2(base2), .len2(len2), .base3(base3), .len3(len3),
        .busy(busy), .done(done), .fault(fault), .cycles(cycles),
        .bytes0(bytes_seen[0]), .bytes1(bytes_seen[1]), .bytes2(bytes_seen[2]), .bytes3(bytes_seen[3]),
        .check0(fold(checksum[0])), .check1(fold(checksum[1])),
        .check2(fold(checksum[2])), .check3(fold(checksum[3]))
    );

    wire [3:0] stream_valid, stream_ready, reader_done, reader_fault;
    wire [127:0] stream_data [0:3];
    reg [3:0] finished;
    reg had_fault;
    wire [3:0] tile_ready, tile_done;
    wire [1:0] flags [0:3];
    wire [3:0] top_valid [0:3];
    wire [127:0] top_index [0:3];
    wire [255:0] top_value [0:3];
    wire [31:0] rows_done [0:3], beats_in [0:3];
    wire [63:0] row_checksum [0:3];
    reg [3:0] tile_finished;
    genvar h;
    generate for (h=0; h<4; h=h+1) begin : heads
        assign stream_ready[h] = !head_mode || had_fault || tile_ready[h];
        kv_q8_head_tile tile (
            .clk(clk), .resetn(resetn && !(busy && had_fault)), .start(start && head_mode),
            .rows(rows), .row_base(h * rows),
            .s_valid(stream_valid[h] && head_mode && busy && !had_fault),
            .s_ready(tile_ready[h]), .s_data(stream_data[h]),
            .busy(), .done(tile_done[h]), .top_valid(top_valid[h]),
            .top_index(top_index[h]), .top_value(top_value[h]), .flags(flags[h]),
            .rows_done(rows_done[h]), .beats_in(beats_in[h]), .checksum(row_checksum[h])
        );
    end endgenerate

    // All result registers are synchronous tile outputs and hold through terminal status.
    wire [1:0] port = result_word[6:5];
    always @* begin
        case (result_word[4:0])
            0: result_data = {20'b0, top_valid[port], 6'b0, flags[port]};
            1: result_data = rows_done[port];
            2: result_data = beats_in[port];
            3: result_data = row_checksum[port][31:0];
            4: result_data = row_checksum[port][63:32];
            8: result_data = top_valid[port][0] ? top_index[port][0+:32] : 0;
            9: result_data = top_valid[port][0] ? top_value[port][0+:32] : 0;
            10: result_data = top_valid[port][0] ? top_value[port][32+:32] : 0;
            11: result_data = top_valid[port][1] ? top_index[port][32+:32] : 0;
            12: result_data = top_valid[port][1] ? top_value[port][64+:32] : 0;
            13: result_data = top_valid[port][1] ? top_value[port][96+:32] : 0;
            14: result_data = top_valid[port][2] ? top_index[port][64+:32] : 0;
            15: result_data = top_valid[port][2] ? top_value[port][128+:32] : 0;
            16: result_data = top_valid[port][2] ? top_value[port][160+:32] : 0;
            17: result_data = top_valid[port][3] ? top_index[port][96+:32] : 0;
            18: result_data = top_valid[port][3] ? top_value[port][192+:32] : 0;
            19: result_data = top_valid[port][3] ? top_value[port][224+:32] : 0;
            default: result_data = 0;
        endcase
    end

    assign m0_axi_arprot = 3'b010;
    assign m0_axi_arcache = 4'b0011;
    assign m0_axi_aruser = 1'b0;
    assign m0_axi_arlock = 1'b0;
    assign m0_axi_arqos = 4'b0000;
    kv_hp_reader hp0 (
        .clk(clk), .resetn(resetn), .start(start),
        .base_addr(base0), .length_bytes(len0),
        .busy(), .done(reader_done[0]), .fault(reader_fault[0]),
        .stream_valid(stream_valid[0]), .stream_ready(stream_ready[0]), .stream_data(stream_data[0]),
        .m_axi_araddr(m0_axi_araddr),
        .m_axi_arlen(m0_axi_arlen),
        .m_axi_arsize(m0_axi_arsize),
        .m_axi_arburst(m0_axi_arburst),
        .m_axi_arvalid(m0_axi_arvalid),
        .m_axi_arready(m0_axi_arready),
        .m_axi_rdata(m0_axi_rdata),
        .m_axi_rresp(m0_axi_rresp),
        .m_axi_rlast(m0_axi_rlast),
        .m_axi_rvalid(m0_axi_rvalid),
        .m_axi_rready(m0_axi_rready)
    );

    assign m1_axi_arprot = 3'b010;
    assign m1_axi_arcache = 4'b0011;
    assign m1_axi_aruser = 1'b0;
    assign m1_axi_arlock = 1'b0;
    assign m1_axi_arqos = 4'b0000;
    kv_hp_reader hp1 (
        .clk(clk), .resetn(resetn), .start(start && mode_dual),
        .base_addr(base1), .length_bytes(len1),
        .busy(), .done(reader_done[1]), .fault(reader_fault[1]),
        .stream_valid(stream_valid[1]), .stream_ready(stream_ready[1]), .stream_data(stream_data[1]),
        .m_axi_araddr(m1_axi_araddr),
        .m_axi_arlen(m1_axi_arlen),
        .m_axi_arsize(m1_axi_arsize),
        .m_axi_arburst(m1_axi_arburst),
        .m_axi_arvalid(m1_axi_arvalid),
        .m_axi_arready(m1_axi_arready),
        .m_axi_rdata(m1_axi_rdata),
        .m_axi_rresp(m1_axi_rresp),
        .m_axi_rlast(m1_axi_rlast),
        .m_axi_rvalid(m1_axi_rvalid),
        .m_axi_rready(m1_axi_rready)
    );

    assign m2_axi_arprot = 3'b010;
    assign m2_axi_arcache = 4'b0011;
    assign m2_axi_aruser = 1'b0;
    assign m2_axi_arlock = 1'b0;
    assign m2_axi_arqos = 4'b0000;
    kv_hp_reader hp2 (
        .clk(clk), .resetn(resetn), .start(start && head_mode),
        .base_addr(base2), .length_bytes(len2),
        .busy(), .done(reader_done[2]), .fault(reader_fault[2]),
        .stream_valid(stream_valid[2]), .stream_ready(stream_ready[2]), .stream_data(stream_data[2]),
        .m_axi_araddr(m2_axi_araddr),
        .m_axi_arlen(m2_axi_arlen),
        .m_axi_arsize(m2_axi_arsize),
        .m_axi_arburst(m2_axi_arburst),
        .m_axi_arvalid(m2_axi_arvalid),
        .m_axi_arready(m2_axi_arready),
        .m_axi_rdata(m2_axi_rdata),
        .m_axi_rresp(m2_axi_rresp),
        .m_axi_rlast(m2_axi_rlast),
        .m_axi_rvalid(m2_axi_rvalid),
        .m_axi_rready(m2_axi_rready)
    );

    assign m3_axi_arprot = 3'b010;
    assign m3_axi_arcache = 4'b0011;
    assign m3_axi_aruser = 1'b0;
    assign m3_axi_arlock = 1'b0;
    assign m3_axi_arqos = 4'b0000;
    kv_hp_reader hp3 (
        .clk(clk), .resetn(resetn), .start(start && head_mode),
        .base_addr(base3), .length_bytes(len3),
        .busy(), .done(reader_done[3]), .fault(reader_fault[3]),
        .stream_valid(stream_valid[3]), .stream_ready(stream_ready[3]), .stream_data(stream_data[3]),
        .m_axi_araddr(m3_axi_araddr),
        .m_axi_arlen(m3_axi_arlen),
        .m_axi_arsize(m3_axi_arsize),
        .m_axi_arburst(m3_axi_arburst),
        .m_axi_arvalid(m3_axi_arvalid),
        .m_axi_arready(m3_axi_arready),
        .m_axi_rdata(m3_axi_rdata),
        .m_axi_rresp(m3_axi_rresp),
        .m_axi_rlast(m3_axi_rlast),
        .m_axi_rvalid(m3_axi_rvalid),
        .m_axi_rready(m3_axi_rready)
    );

    genvar i;
    generate for (i = 0; i < 4; i = i + 1) begin : meters
        always @(posedge clk) begin
            if (!resetn || start) begin
                bytes_seen[i] <= 0;
                checksum[i] <= 0;
            end else if (busy && stream_valid[i] && stream_ready[i]) begin
                bytes_seen[i] <= bytes_seen[i] + 32'd16;
                checksum[i] <= checksum[i] ^ stream_data[i];
            end
        end
    end endgenerate

    always @(posedge clk) begin
        if (!resetn) begin
            busy <= 0;
            done <= 0;
            fault <= 0;
            cycles <= 0;
            tile_finished <= 0;
            finished <= 0;
            had_fault <= 0;
        end else if (start) begin
            busy <= 1;
            done <= 0;
            fault <= 0;
            cycles <= 0;
            tile_finished <= 0;
            finished <= {~head_mode, ~head_mode, ~mode_dual, 1'b0};
            had_fault <= 0;
        end else if (busy) begin
            cycles <= cycles + 1'b1;
            tile_finished <= tile_finished | tile_done;
            finished <= finished | reader_done;
            had_fault <= had_fault | (|(reader_fault & reader_done));
            // One accounting cycle after the terminal pulse includes the final data beat.
            if (&finished && (!head_mode || had_fault || (&tile_finished))) begin
                busy <= 0;
                done <= 1;
                fault <= had_fault || bytes_seen[0] != len0 ||
                         (mode_dual && bytes_seen[1] != len1) ||
                         (head_mode && (rows_done[0] != rows || rows_done[1] != rows ||
                                        rows_done[2] != rows || rows_done[3] != rows ||
                                        bytes_seen[2] != len2 || bytes_seen[3] != len3 ||
                                        beats_in[0] != (len0 >> 4) || beats_in[1] != (len1 >> 4) ||
                                        beats_in[2] != (len2 >> 4) || beats_in[3] != (len3 >> 4)));
            end
        end
    end
endmodule
