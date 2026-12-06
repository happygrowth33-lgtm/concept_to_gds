// Dual 128-bit HP AXI4 burst transport wrapper with 'KHB1' AXI4-Lite CSR ABI,
// single-port / dual-port modes, byte/beat/cycle counters, 32-bit word XOR checksums,
// and optional downstream compute stream ports with independent backpressure.
`default_nettype none

module kv_hp_dual_reader #(
    parameter integer MAX_BURST_BEATS     = 16,
    parameter integer MAX_OUTSTANDING     = 8,
    parameter integer FIFO_DEPTH          = 128,
    parameter integer ENABLE_COMPUTE_PORT = 1
) (
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 CLK CLK", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME CLK, ASSOCIATED_BUSIF S_AXI:M_AXI_HP0:M_AXI_HP1, ASSOCIATED_RESET resetn" *)
    input  wire         clk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 RST RST", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME RST, POLARITY ACTIVE_LOW" *)
    input  wire         resetn,

    // 32-bit AXI4-Lite CSR Slave (4 KiB aperture at 0xA0020000, 'KHB1' = 0x4b484231)
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME S_AXI, PROTOCOL AXI4LITE, DATA_WIDTH 32, ADDR_WIDTH 6, READ_WRITE_MODE READ_WRITE" *)
    input  wire [5:0]   s_axi_awaddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWPROT" *)  input  wire [2:0]   s_axi_awprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWVALID" *) input  wire         s_axi_awvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWREADY" *) output wire         s_axi_awready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WDATA" *)   input  wire [31:0]  s_axi_wdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WSTRB" *)   input  wire [3:0]   s_axi_wstrb,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WVALID" *)  input  wire         s_axi_wvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WREADY" *)  output wire         s_axi_wready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BRESP" *)   output reg  [1:0]   s_axi_bresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BVALID" *)  output reg          s_axi_bvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BREADY" *)  input  wire         s_axi_bready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARADDR" *)  input  wire [5:0]   s_axi_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARPROT" *)  input  wire [2:0]   s_axi_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARVALID" *) input  wire         s_axi_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARREADY" *) output wire         s_axi_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RDATA" *)   output reg  [31:0]  s_axi_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RRESP" *)   output reg  [1:0]   s_axi_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RVALID" *)  output reg          s_axi_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RREADY" *)  input  wire         s_axi_rready,

    // Port 0: 128-bit AXI4 Read-Only Master (S_AXI_HP0_FPD)
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 ARADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME M_AXI_HP0, PROTOCOL AXI4, DATA_WIDTH 128, ADDR_WIDTH 32, READ_WRITE_MODE READ_ONLY, NUM_READ_OUTSTANDING 8, MAX_BURST_LENGTH 16, ARUSER_WIDTH 1" *)
    output wire [31:0]  m_axi_hp0_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 ARLEN" *)   output wire [7:0]   m_axi_hp0_arlen,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 ARSIZE" *)  output wire [2:0]   m_axi_hp0_arsize,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 ARBURST" *) output wire [1:0]   m_axi_hp0_arburst,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 ARPROT" *)  output wire [2:0]   m_axi_hp0_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 ARCACHE" *) output wire [3:0]   m_axi_hp0_arcache,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 ARLOCK" *)  output wire         m_axi_hp0_arlock,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 ARUSER" *)  output wire         m_axi_hp0_aruser,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 ARQOS" *)   output wire [3:0]   m_axi_hp0_arqos,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 ARVALID" *) output wire         m_axi_hp0_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 ARREADY" *) input  wire         m_axi_hp0_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 RDATA" *)   input  wire [127:0] m_axi_hp0_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 RRESP" *)   input  wire [1:0]   m_axi_hp0_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 RLAST" *)   input  wire         m_axi_hp0_rlast,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 RVALID" *)  input  wire         m_axi_hp0_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP0 RREADY" *)  output wire         m_axi_hp0_rready,

    // Port 1: 128-bit AXI4 Read-Only Master (S_AXI_HP1_FPD)
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 ARADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME M_AXI_HP1, PROTOCOL AXI4, DATA_WIDTH 128, ADDR_WIDTH 32, READ_WRITE_MODE READ_ONLY, NUM_READ_OUTSTANDING 8, MAX_BURST_LENGTH 16, ARUSER_WIDTH 1" *)
    output wire [31:0]  m_axi_hp1_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 ARLEN" *)   output wire [7:0]   m_axi_hp1_arlen,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 ARSIZE" *)  output wire [2:0]   m_axi_hp1_arsize,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 ARBURST" *) output wire [1:0]   m_axi_hp1_arburst,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 ARPROT" *)  output wire [2:0]   m_axi_hp1_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 ARCACHE" *) output wire [3:0]   m_axi_hp1_arcache,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 ARLOCK" *)  output wire         m_axi_hp1_arlock,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 ARUSER" *)  output wire         m_axi_hp1_aruser,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 ARQOS" *)   output wire [3:0]   m_axi_hp1_arqos,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 ARVALID" *) output wire         m_axi_hp1_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 ARREADY" *) input  wire         m_axi_hp1_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 RDATA" *)   input  wire [127:0] m_axi_hp1_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 RRESP" *)   input  wire [1:0]   m_axi_hp1_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 RLAST" *)   input  wire         m_axi_hp1_rlast,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 RVALID" *)  input  wire         m_axi_hp1_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 M_AXI_HP1 RREADY" *)  output wire         m_axi_hp1_rready,

    // Downstream 128-bit compute stream ports (active when mode[1] == 1; independent backpressure)
    output wire         s0_valid,
    output wire [127:0] s0_data,
    input  wire         s0_ready,
    output wire         s1_valid,
    output wire [127:0] s1_data,
    input  wire         s1_ready
);
    localparam [1:0]  AXI_OKAY  = 2'b00,
                      AXI_SLVERR = 2'b10;
    localparam [31:0] CORE_ID   = 32'h4b484231; // 'KHB1'
    localparam [31:0] FEATURES  = (ENABLE_COMPUTE_PORT != 0) ? 32'h0000_0003 : 32'h0000_0001;

    wire _unused_prot = ^s_axi_awprot ^ ^s_axi_arprot;

    // Constant AXI4 master sidebands
    assign m_axi_hp0_arprot  = 3'b010;
    assign m_axi_hp0_arcache = 4'b0011;
    assign m_axi_hp0_arlock  = 1'b0;
    assign m_axi_hp0_aruser  = 1'b0;
    assign m_axi_hp0_arqos   = 4'b0000;

    assign m_axi_hp1_arprot  = 3'b010;
    assign m_axi_hp1_arcache = 4'b0011;
    assign m_axi_hp1_arlock  = 1'b0;
    assign m_axi_hp1_aruser  = 1'b0;
    assign m_axi_hp1_arqos   = 4'b0000;

    // Staged CSR configuration & sticky status
    reg [31:0] mode_reg;
    reg [31:0] base0_reg, len0_reg;
    reg [31:0] base1_reg, len1_reg;

    reg        run0, run1;
    reg        start0, start1;
    reg        done_sticky, fault_sticky;
    reg        err0_seen, err1_seen;

    reg [31:0] cycles_reg;
    reg [31:0] bytes0_reg, bytes1_reg;
    reg [31:0] beats0_reg, beats1_reg;
    reg [31:0] checksum0_reg, checksum1_reg;

    wire busy = run0 || run1;

    // Reader 0 & Reader 1 instances
    wire         r0_busy, r0_done, r0_fault, r0_valid, r0_ready;
    wire [127:0] r0_data;
    wire         r1_busy, r1_done, r1_fault, r1_valid, r1_ready;
    wire [127:0] r1_data;
    wire _unused_rbusy = r0_busy ^ r1_busy;

    kv_hp_reader #(
        .MAX_BURST_BEATS(MAX_BURST_BEATS),
        .MAX_OUTSTANDING(MAX_OUTSTANDING),
        .FIFO_DEPTH(FIFO_DEPTH)
    ) u_reader0 (
        .clk           (clk),
        .resetn        (resetn),
        .start         (start0),
        .base_addr     (base0_reg),
        .length_bytes  (len0_reg),
        .busy          (r0_busy),
        .done          (r0_done),
        .fault         (r0_fault),
        .stream_valid  (r0_valid),
        .stream_data   (r0_data),
        .stream_ready  (r0_ready),
        .m_axi_araddr  (m_axi_hp0_araddr),
        .m_axi_arlen   (m_axi_hp0_arlen),
        .m_axi_arsize  (m_axi_hp0_arsize),
        .m_axi_arburst (m_axi_hp0_arburst),
        .m_axi_arvalid (m_axi_hp0_arvalid),
        .m_axi_arready (m_axi_hp0_arready),
        .m_axi_rdata   (m_axi_hp0_rdata),
        .m_axi_rresp   (m_axi_hp0_rresp),
        .m_axi_rlast   (m_axi_hp0_rlast),
        .m_axi_rvalid  (m_axi_hp0_rvalid),
        .m_axi_rready  (m_axi_hp0_rready)
    );

    kv_hp_reader #(
        .MAX_BURST_BEATS(MAX_BURST_BEATS),
        .MAX_OUTSTANDING(MAX_OUTSTANDING),
        .FIFO_DEPTH(FIFO_DEPTH)
    ) u_reader1 (
        .clk           (clk),
        .resetn        (resetn),
        .start         (start1),
        .base_addr     (base1_reg),
        .length_bytes  (len1_reg),
        .busy          (r1_busy),
        .done          (r1_done),
        .fault         (r1_fault),
        .stream_valid  (r1_valid),
        .stream_data   (r1_data),
        .stream_ready  (r1_ready),
        .m_axi_araddr  (m_axi_hp1_araddr),
        .m_axi_arlen   (m_axi_hp1_arlen),
        .m_axi_arsize  (m_axi_hp1_arsize),
        .m_axi_arburst (m_axi_hp1_arburst),
        .m_axi_arvalid (m_axi_hp1_arvalid),
        .m_axi_arready (m_axi_hp1_arready),
        .m_axi_rdata   (m_axi_hp1_rdata),
        .m_axi_rresp   (m_axi_hp1_rresp),
        .m_axi_rlast   (m_axi_hp1_rlast),
        .m_axi_rvalid  (m_axi_hp1_rvalid),
        .m_axi_rready  (m_axi_hp1_rready)
    );

    // Stream routing: mode_reg[1]==0 -> internal line-rate checksum sink; mode_reg[1]==1 -> external compute stream
    wire ext_stream = (ENABLE_COMPUTE_PORT != 0) && mode_reg[1];

    assign s0_valid = ext_stream ? r0_valid : 1'b0;
    assign s0_data  = r0_data;
    assign r0_ready = ext_stream ? s0_ready : 1'b1;

    assign s1_valid = ext_stream ? r1_valid : 1'b0;
    assign s1_data  = r1_data;
    assign r1_ready = ext_stream ? s1_ready : 1'b1;

    wire s0_fire = r0_valid && r0_ready;
    wire s1_fire = r1_valid && r1_ready;

    wire [31:0] beat0_xor = r0_data[31:0] ^ r0_data[63:32] ^ r0_data[95:64] ^ r0_data[127:96];
    wire [31:0] beat1_xor = r1_data[31:0] ^ r1_data[63:32] ^ r1_data[95:64] ^ r1_data[127:96];

    // AXI4-Lite split AW/W write channel handling
    reg        aw_pending, w_pending;
    reg [5:0]  awaddr_q;
    reg [31:0] wdata_q;
    reg [3:0]  wstrb_q;

    assign s_axi_awready = resetn && !aw_pending && (!s_axi_bvalid || s_axi_bready);
    assign s_axi_wready  = resetn && !w_pending  && (!s_axi_bvalid || s_axi_bready);
    assign s_axi_arready = resetn && (!s_axi_rvalid || s_axi_rready);

    wire aw_fire = s_axi_awvalid && s_axi_awready;
    wire w_fire  = s_axi_wvalid  && s_axi_wready;
    wire write_commit = (aw_pending || aw_fire) && (w_pending || w_fire);
    wire [5:0]  wr_addr = aw_pending ? awaddr_q : s_axi_awaddr;
    wire [31:0] wr_data = w_pending  ? wdata_q  : s_axi_wdata;
    wire [3:0]  wr_strb = w_pending  ? wstrb_q  : s_axi_wstrb;

    // Pre-start span check for CSR 0x00 write
    wire [32:0] end0 = {1'b0, base0_reg} + {1'b0, len0_reg};
    wire [32:0] end1 = {1'b0, base1_reg} + {1'b0, len1_reg};
    wire span0_ok = (base0_reg[3:0] == 4'b0) && (len0_reg != 32'd0) &&
                    (len0_reg[3:0] == 4'b0) && (end0 <= 33'h0_8000_0000);
    wire span1_ok = !mode_reg[0] ||
                    ((base1_reg[3:0] == 4'b0) && (len1_reg != 32'd0) &&
                     (len1_reg[3:0] == 4'b0) && (end1 <= 33'h0_8000_0000));
    wire mode_allowed = (ENABLE_COMPUTE_PORT != 0) ? ((mode_reg & ~32'h0000_0003) == 32'd0)
                                                   : ((mode_reg & ~32'h0000_0001) == 32'd0);

    wire run0_next = run0 && !r0_done;
    wire run1_next = run1 && !r1_done;
    wire err0_next = err0_seen || (run0 && r0_done && r0_fault);
    wire err1_next = err1_seen || (run1 && r1_done && r1_fault);

    always @(posedge clk) begin
        if (!resetn) begin
            mode_reg      <= 32'd0;
            base0_reg     <= 32'd0;
            len0_reg      <= 32'd0;
            base1_reg     <= 32'd0;
            len1_reg      <= 32'd0;
            run0          <= 1'b0;
            run1          <= 1'b0;
            start0        <= 1'b0;
            start1        <= 1'b0;
            done_sticky   <= 1'b0;
            fault_sticky  <= 1'b0;
            err0_seen     <= 1'b0;
            err1_seen     <= 1'b0;
            cycles_reg    <= 32'd0;
            bytes0_reg    <= 32'd0;
            bytes1_reg    <= 32'd0;
            beats0_reg    <= 32'd0;
            beats1_reg    <= 32'd0;
            checksum0_reg <= 32'd0;
            checksum1_reg <= 32'd0;
            aw_pending    <= 1'b0;
            w_pending     <= 1'b0;
            awaddr_q      <= 6'd0;
            wdata_q       <= 32'd0;
            wstrb_q       <= 4'd0;
            s_axi_bvalid  <= 1'b0;
            s_axi_bresp   <= AXI_OKAY;
            s_axi_rvalid  <= 1'b0;
            s_axi_rresp   <= AXI_OKAY;
            s_axi_rdata   <= 32'd0;
        end else begin
            start0 <= 1'b0;
            start1 <= 1'b0;

            // Active run progress & counters
            if (busy) begin
                if (cycles_reg != 32'hffff_ffff)
                    cycles_reg <= cycles_reg + 32'd1;
                if (s0_fire) begin
                    bytes0_reg    <= bytes0_reg + 32'd16;
                    beats0_reg    <= beats0_reg + 32'd1;
                    checksum0_reg <= checksum0_reg ^ beat0_xor;
                end
                if (s1_fire) begin
                    bytes1_reg    <= bytes1_reg + 32'd16;
                    beats1_reg    <= beats1_reg + 32'd1;
                    checksum1_reg <= checksum1_reg ^ beat1_xor;
                end
                run0      <= run0_next;
                run1      <= run1_next;
                err0_seen <= err0_next;
                err1_seen <= err1_next;
                if (!run0_next && !run1_next) begin
                    done_sticky  <= 1'b1;
                    fault_sticky <= err0_next || err1_next;
                end
            end

            // AXI4-Lite write channel
            if (aw_fire) begin
                awaddr_q   <= s_axi_awaddr;
                aw_pending <= 1'b1;
            end
            if (w_fire) begin
                wdata_q   <= s_axi_wdata;
                wstrb_q   <= s_axi_wstrb;
                w_pending <= 1'b1;
            end
            if (s_axi_bvalid && s_axi_bready)
                s_axi_bvalid <= 1'b0;

            if (write_commit) begin
                aw_pending   <= 1'b0;
                w_pending    <= 1'b0;
                s_axi_bvalid <= 1'b1;
                s_axi_bresp  <= AXI_SLVERR;
                if (!busy && wr_strb == 4'hf && wr_addr[1:0] == 2'b00) begin
                    case (wr_addr)
                        6'h00: begin
                            if (wr_data == 32'd1 && mode_allowed && span0_ok && span1_ok) begin
                                s_axi_bresp   <= AXI_OKAY;
                                start0        <= 1'b1;
                                start1        <= mode_reg[0];
                                run0          <= 1'b1;
                                run1          <= mode_reg[0];
                                done_sticky   <= 1'b0;
                                fault_sticky  <= 1'b0;
                                err0_seen     <= 1'b0;
                                err1_seen     <= 1'b0;
                                cycles_reg    <= 32'd0;
                                bytes0_reg    <= 32'd0;
                                bytes1_reg    <= 32'd0;
                                beats0_reg    <= 32'd0;
                                beats1_reg    <= 32'd0;
                                checksum0_reg <= 32'd0;
                                checksum1_reg <= 32'd0;
                            end
                        end
                        6'h08: begin
                            if ((ENABLE_COMPUTE_PORT != 0) ? ((wr_data & ~32'h3) == 32'd0)
                                                           : ((wr_data & ~32'h1) == 32'd0)) begin
                                mode_reg    <= wr_data;
                                s_axi_bresp <= AXI_OKAY;
                            end
                        end
                        6'h0c: begin base0_reg <= wr_data; s_axi_bresp <= AXI_OKAY; end
                        6'h10: begin len0_reg  <= wr_data; s_axi_bresp <= AXI_OKAY; end
                        6'h14: begin base1_reg <= wr_data; s_axi_bresp <= AXI_OKAY; end
                        6'h18: begin len1_reg  <= wr_data; s_axi_bresp <= AXI_OKAY; end
                        default: s_axi_bresp <= AXI_SLVERR;
                    endcase
                end
            end

            // AXI4-Lite read channel
            if (s_axi_rvalid && s_axi_rready)
                s_axi_rvalid <= 1'b0;

            if (s_axi_arvalid && s_axi_arready) begin
                s_axi_rvalid <= 1'b1;
                s_axi_rresp  <= AXI_OKAY;
                if (s_axi_araddr[1:0] != 2'b00) begin
                    s_axi_rresp <= AXI_SLVERR;
                    s_axi_rdata <= 32'd0;
                end else begin
                    case (s_axi_araddr)
                        6'h00: s_axi_rdata <= {29'd0, fault_sticky, done_sticky, busy};
                        6'h04: s_axi_rdata <= CORE_ID;
                        6'h08: s_axi_rdata <= mode_reg;
                        6'h0c: s_axi_rdata <= base0_reg;
                        6'h10: s_axi_rdata <= len0_reg;
                        6'h14: s_axi_rdata <= base1_reg;
                        6'h18: s_axi_rdata <= len1_reg;
                        6'h1c: s_axi_rdata <= cycles_reg;
                        6'h20: s_axi_rdata <= bytes0_reg;
                        6'h24: s_axi_rdata <= bytes1_reg;
                        6'h28: s_axi_rdata <= checksum0_reg;
                        6'h2c: s_axi_rdata <= checksum1_reg;
                        6'h30: s_axi_rdata <= FEATURES;
                        6'h34: s_axi_rdata <= beats0_reg;
                        6'h38: s_axi_rdata <= beats1_reg;
                        default: begin
                            s_axi_rresp <= AXI_SLVERR;
                            s_axi_rdata <= 32'd0;
                        end
                    endcase
                end
            end
        end
    end
endmodule

`default_nettype wire
