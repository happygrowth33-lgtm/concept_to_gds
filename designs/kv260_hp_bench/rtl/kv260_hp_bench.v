module kv260_hp_bench (
    (* X_INTERFACE_INFO="xilinx.com:signal:clock:1.0 clk CLK", X_INTERFACE_PARAMETER="XIL_INTERFACENAME clk, ASSOCIATED_BUSIF S_AXI:M0_AXI:M1_AXI, ASSOCIATED_RESET resetn" *)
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
    output wire [3:0] m1_axi_arqos
);

    wire start, mode_dual, row_mode;
    wire [5:0] blocks;
    wire [6:0] result_index;
    wire [31:0] result_data;
    wire [31:0] base0, base1, len0, len1;
    reg busy, done, fault;
    reg [31:0] cycles;
    reg [31:0] bytes_seen [0:1];
    reg [127:0] checksum [0:1];
    function [31:0] fold(input [127:0] data);
        fold = data[31:0] ^ data[63:32] ^ data[95:64] ^ data[127:96];
    endfunction
    kv_hp_control #(.ENABLE_ROW(1)) control (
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
        .row_mode(row_mode), .blocks(blocks), .result_data(result_data), .result_index(result_index),
        .base0(base0), .len0(len0), .base1(base1), .len1(len1),
        .busy(busy), .done(done), .fault(fault), .cycles(cycles),
        .bytes0(bytes_seen[0]), .bytes1(bytes_seen[1]),
        .check0(fold(checksum[0])), .check1(fold(checksum[1]))
    );

    wire [1:0] stream_valid, stream_ready, reader_done, reader_fault;
    wire [127:0] stream_data [0:1];
    reg [1:0] finished;
    reg had_fault;
    wire row_ready;
    wire row_start = start && row_mode;
    assign stream_ready[0] = !row_mode || row_ready;
    assign stream_ready[1] = 1'b1;
    kv_row_accel row (
        .clk(clk), .resetn(resetn), .start(row_start),
        .stream_valid(stream_valid[0] && row_mode && busy), .stream_ready(row_ready),
        .stream_data(stream_data[0]), .blocks(blocks),
        .result_index(result_index), .result_data(result_data)
    );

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

    genvar i;
    generate for (i = 0; i < 2; i = i + 1) begin : meters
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
            finished <= 0;
            had_fault <= 0;
        end else if (start) begin
            busy <= 1;
            done <= 0;
            fault <= 0;
            cycles <= 0;
            finished <= {~mode_dual, 1'b0};
            had_fault <= 0;
        end else if (busy) begin
            cycles <= cycles + 1'b1;
            finished <= finished | reader_done;
            had_fault <= had_fault | (|(reader_fault & reader_done));
            // One accounting cycle after the terminal pulse includes the final data beat.
            if (&finished && (!row_mode || had_fault || blocks == 20)) begin
                busy <= 0;
                done <= 1;
                fault <= had_fault || bytes_seen[0] != len0 ||
                         (mode_dual && bytes_seen[1] != len1);
            end
        end
    end
endmodule
