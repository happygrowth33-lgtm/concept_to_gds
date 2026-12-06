// A read-only, single-outstanding AXI4 master and an independent AXI4-Lite CSR slave.
module kv260_q8_burst (
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 CLK CLK", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME CLK, ASSOCIATED_BUSIF S_AXI:M_AXI, ASSOCIATED_RESET resetn" *)
    input wire clk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 RST RST", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME RST, POLARITY ACTIVE_LOW" *)
    input wire resetn,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME S_AXI, PROTOCOL AXI4LITE, DATA_WIDTH 32, ADDR_WIDTH 6, READ_WRITE_MODE READ_WRITE" *)
    input wire [5:0] s_axi_awaddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWPROT" *) input wire [2:0] s_axi_awprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWVALID" *) input wire s_axi_awvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWREADY" *) output wire s_axi_awready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WDATA" *) input wire [31:0] s_axi_wdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WSTRB" *) input wire [3:0] s_axi_wstrb,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WVALID" *) input wire s_axi_wvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WREADY" *) output wire s_axi_wready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BRESP" *) output reg [1:0] s_axi_bresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BVALID" *) output reg s_axi_bvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BREADY" *) input wire s_axi_bready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARADDR" *) input wire [5:0] s_axi_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARPROT" *) input wire [2:0] s_axi_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARVALID" *) input wire s_axi_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARREADY" *) output wire s_axi_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RDATA" *) output reg [31:0] s_axi_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RRESP" *) output reg [1:0] s_axi_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RVALID" *) output reg s_axi_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RREADY" *) input wire s_axi_rready,

    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME M_AXI, PROTOCOL AXI4, DATA_WIDTH 64, ADDR_WIDTH 32, READ_WRITE_MODE READ_ONLY, NUM_READ_OUTSTANDING 1, MAX_BURST_LENGTH 8, ARUSER_WIDTH 1" *)
    output wire [31:0] m_axi_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARLEN" *) output wire [7:0] m_axi_arlen,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARSIZE" *) output wire [2:0] m_axi_arsize,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARBURST" *) output wire [1:0] m_axi_arburst,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARPROT" *) output wire [2:0] m_axi_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARCACHE" *) output wire [3:0] m_axi_arcache,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARLOCK" *) output wire m_axi_arlock,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARUSER" *) output wire m_axi_aruser,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARQOS" *) output wire [3:0] m_axi_arqos,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARVALID" *) output wire m_axi_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI ARREADY" *) input wire m_axi_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI RDATA" *) input wire [63:0] m_axi_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI RRESP" *) input wire [1:0] m_axi_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI RLAST" *) input wire m_axi_rlast,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI RVALID" *) input wire m_axi_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI RREADY" *) output wire m_axi_rready
);
    localparam [1:0] OKAY = 2'b00, SLVERR = 2'b10;
    localparam [1:0] IDLE = 0, ADDRESS = 1, DATA = 2, DRAIN = 3;
    reg [1:0] state;
    wire busy = state != IDLE;
    reg done, fault;
    reg [31:0] base_addr, result, count;

    // Latch either half of a split Lite write until its partner arrives.
    reg aw_pending, w_pending;
    reg [5:0] awaddr_q;
    reg [31:0] wdata_q;
    reg [3:0] wstrb_q;
    assign s_axi_awready = resetn && !aw_pending && !s_axi_bvalid;
    assign s_axi_wready  = resetn && !w_pending && !s_axi_bvalid;
    assign s_axi_arready = resetn && !s_axi_rvalid;
    wire aw_fire = s_axi_awvalid && s_axi_awready;
    wire w_fire = s_axi_wvalid && s_axi_wready;
    wire write = (aw_pending || aw_fire) && (w_pending || w_fire);
    wire [5:0] write_addr = aw_pending ? awaddr_q : s_axi_awaddr;
    wire [31:0] write_data = w_pending ? wdata_q : s_axi_wdata;
    wire [3:0] write_strb = w_pending ? wstrb_q : s_axi_wstrb;

    assign m_axi_araddr = base_addr;
    assign m_axi_arlen = 8'd7;
    assign m_axi_arsize = 3'd3;
    assign m_axi_arburst = 2'b01;
    assign m_axi_arprot = 3'b010;   // Non-secure data read.
    assign m_axi_arcache = 4'b0011; // Normal, non-cacheable bufferable.
    assign m_axi_aruser = 1'b0;
    assign m_axi_arqos = 4'b0000;
    assign m_axi_arlock = 1'b0;
    assign m_axi_arvalid = resetn && state == ADDRESS;
    assign m_axi_rready = resetn && (state == DATA || state == DRAIN);

    reg [2:0] beat;
    reg response_error;
    reg [63:0] x_words [0:3];
    reg signed [31:0] accumulator;
    function signed [31:0] dot8(input [63:0] x, input [63:0] y);
        integer i;
        reg signed [15:0] product;
        begin
            dot8 = 0;
            for (i = 0; i < 8; i = i + 1) begin
                product = $signed(x[8*i +: 8]) * $signed(y[8*i +: 8]);
                dot8 = dot8 + {{16{product[15]}}, product};
            end
        end
    endfunction
    wire [31:0] partial_sum = accumulator + dot8(x_words[beat[1:0]], m_axi_rdata);

    always @(posedge clk) begin
        if (!resetn) begin
            state <= IDLE;
            done <= 0;
            fault <= 0;
            base_addr <= 0;
            result <= 0;
            count <= 0;
            beat <= 0;
            accumulator <= 0;
            response_error <= 0;
            aw_pending <= 0;
            w_pending <= 0;
            s_axi_bvalid <= 0;
            s_axi_bresp <= OKAY;
            s_axi_rvalid <= 0;
            s_axi_rresp <= OKAY;
            s_axi_rdata <= 0;
        end else begin
            if (aw_fire) begin
                awaddr_q <= s_axi_awaddr;
                aw_pending <= 1;
            end
            if (w_fire) begin
                wdata_q <= s_axi_wdata;
                wstrb_q <= s_axi_wstrb;
                w_pending <= 1;
            end
            if (s_axi_bvalid && s_axi_bready)
                s_axi_bvalid <= 0;
            if (write) begin
                aw_pending <= 0;
                w_pending <= 0;
                s_axi_bvalid <= 1;
                s_axi_bresp <= SLVERR;
                if (!busy && write_strb == 4'hf) begin
                    case (write_addr)
                        6'h04: begin
                            base_addr <= write_data;
                            s_axi_bresp <= OKAY;
                        end
                        6'h00: if (write_data == 1 && !base_addr[31] && base_addr[5:0] == 0) begin
                            state <= ADDRESS;
                            s_axi_bresp <= OKAY;
                            done <= 0;
                            fault <= 0;
                            result <= 0;
                            beat <= 0;
                            accumulator <= 0;
                            response_error <= 0;
                        end
                        default: s_axi_bresp <= SLVERR;
                    endcase
                end
            end

            if (s_axi_rvalid && s_axi_rready)
                s_axi_rvalid <= 0;
            if (s_axi_arvalid && s_axi_arready) begin
                s_axi_rvalid <= 1;
                s_axi_rresp <= OKAY;
                case (s_axi_araddr)
                    6'h00: s_axi_rdata <= {29'b0, fault, done, busy};
                    6'h04: s_axi_rdata <= base_addr;
                    6'h08: s_axi_rdata <= result;
                    6'h0c: s_axi_rdata <= count;
                    default: begin
                        s_axi_rresp <= SLVERR;
                        s_axi_rdata <= 0;
                    end
                endcase
            end

            if (m_axi_arvalid && m_axi_arready)
                state <= DATA;
            if (m_axi_rvalid && m_axi_rready) begin
                if (m_axi_rlast) begin
                    state <= IDLE;
                    done <= 1;
                    if (state == DATA && beat == 7 && !response_error && m_axi_rresp == OKAY) begin
                        result <= partial_sum;
                        count <= count + 1'b1;
                    end else begin
                        fault <= 1;
                        result <= 0;
                    end
                end else if (state == DATA) begin
                    if (m_axi_rresp != OKAY)
                        response_error <= 1;
                    if (beat == 7)
                        state <= DRAIN;
                    else begin
                        if (!beat[2])
                            x_words[beat[1:0]] <= m_axi_rdata;
                        else
                            accumulator <= partial_sum;
                        beat <= beat + 1'b1;
                    end
                end
            end
        end
    end
endmodule
