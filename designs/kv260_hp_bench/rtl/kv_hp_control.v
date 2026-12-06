// Bulk DDR KHB1 control ABI, with optional KHC1 live projection support.
module kv_hp_control #(parameter ENABLE_ROW = 1'b0) (
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 CLK CLK", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME CLK, ASSOCIATED_BUSIF S_AXI, ASSOCIATED_RESET resetn" *)
    input wire clk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 RST RST", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME RST, POLARITY ACTIVE_LOW" *)
    input wire resetn,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWADDR", X_INTERFACE_PARAMETER = "XIL_INTERFACENAME S_AXI, PROTOCOL AXI4LITE, DATA_WIDTH 32, ADDR_WIDTH 12, READ_WRITE_MODE READ_WRITE" *)
    input wire [11:0] s_axi_awaddr,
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
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARADDR" *) input wire [11:0] s_axi_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARPROT" *) input wire [2:0] s_axi_arprot,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARVALID" *) input wire s_axi_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARREADY" *) output wire s_axi_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RDATA" *) output reg [31:0] s_axi_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RRESP" *) output reg [1:0] s_axi_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RVALID" *) output reg s_axi_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RREADY" *) input wire s_axi_rready,

    output reg start,
    output reg mode_dual,
    output reg [31:0] base0, len0, base1, len1,
    input wire busy, done, fault,
    input wire [31:0] cycles, bytes0, bytes1, check0, check1,
    output reg row_mode,
    input wire [5:0] blocks,
    input wire [31:0] result_data,
    output wire [6:0] result_index
);
    localparam [1:0] OKAY = 2'b00, SLVERR = 2'b10;
    localparam [11:0] CMD = 12'h000, ID = 12'h004, MODE = 12'h008,
                      BASE0 = 12'h00c, LEN0 = 12'h010, BASE1 = 12'h014,
                      LEN1 = 12'h018, CYCLES = 12'h01c, BYTES0 = 12'h020,
                      BYTES1 = 12'h024, CHECK0 = 12'h028, CHECK1 = 12'h02c,
                      FEATURES = 12'h030, BLOCKS = 12'h034;

    reg have_aw, have_w;
    reg [11:0] saved_addr;
    reg [31:0] saved_data;
    reg [3:0] saved_strb;

    // Command validation takes one extra cycle to register the 33-bit sums.
    // No further writes are accepted during validation or an outstanding B.
    reg validating;
    reg [32:0] end0, end1;
    wire idle_write = resetn && !s_axi_bvalid && !validating;
    assign s_axi_awready = idle_write && !have_aw;
    assign s_axi_wready = idle_write && !have_w;
    assign s_axi_arready = resetn && !s_axi_rvalid;
    wire aw_fire = s_axi_awvalid && s_axi_awready;
    wire w_fire = s_axi_wvalid && s_axi_wready;
    wire wr = (have_aw || aw_fire) && (have_w || w_fire);
    wire [11:0] wr_addr = have_aw ? saved_addr : s_axi_awaddr;
    wire [31:0] wr_data = have_w ? saved_data : s_axi_wdata;
    wire [3:0] wr_strb = have_w ? saved_strb : s_axi_wstrb;
    wire active = busy || start;

    // Results describe the last accepted command. Editing the next descriptor
    // must neither expose a stale result nor hide a previously completed row.
    reg last_was_row;
    wire [9:0] word_offset = s_axi_araddr[11:2] - 10'h040;
    wire in_window = s_axi_araddr[1:0] == 0 && word_offset < 10'd80;
    assign result_index = ENABLE_ROW && in_window ? word_offset[6:0] : 7'd0;
    wire row_ready = ENABLE_ROW && last_was_row && !active && done && !fault && blocks == 20;

    function legal_range(input [31:0] addr, input [31:0] length, input [32:0] end_exclusive);
        begin
            legal_range = (addr[3:0] == 0) && (length[3:0] == 0) &&
                          length != 0 && end_exclusive <= 33'h080000000;
        end
    endfunction
    wire disjoint = end0 <= {1'b0,base1} || end1 <= {1'b0,base0};
    wire legal = legal_range(base0, len0, end0) && (!row_mode || len0 == 1280) &&
                 (!mode_dual || (legal_range(base1, len1, end1) && disjoint));

    always @(posedge clk) begin
        if (!resetn) begin
            start <= 0;
            mode_dual <= 0;
            row_mode <= 0;
            last_was_row <= 0;
            base0 <= 0;
            len0 <= 0;
            base1 <= 0;
            len1 <= 0;
            have_aw <= 0;
            have_w <= 0;
            validating <= 0;
            s_axi_bvalid <= 0;
            s_axi_bresp <= OKAY;
            s_axi_rvalid <= 0;
            s_axi_rresp <= OKAY;
            s_axi_rdata <= 0;
        end else begin
            start <= 0;
            if (s_axi_bvalid && s_axi_bready)
                s_axi_bvalid <= 0;
            if (aw_fire) begin
                have_aw <= 1;
                saved_addr <= s_axi_awaddr;
            end
            if (w_fire) begin
                have_w <= 1;
                saved_data <= s_axi_wdata;
                saved_strb <= s_axi_wstrb;
            end
            if (wr) begin
                have_aw <= 0;
                have_w <= 0;
                s_axi_bvalid <= 1;
                s_axi_bresp <= SLVERR;
                if (!active && wr_strb == 4'hf) begin
                    case (wr_addr)
                        CMD: if (wr_data == 1) begin
                            end0 <= {1'b0,base0} + {1'b0,len0};
                            end1 <= {1'b0,base1} + {1'b0,len1};
                            validating <= 1;
                            s_axi_bvalid <= 0;
                        end
                        MODE: if (wr_data <= 1 || (ENABLE_ROW && wr_data == 2)) begin
                            mode_dual <= wr_data[0];
                            row_mode <= wr_data[1];
                            s_axi_bresp <= OKAY;
                        end
                        BASE0: begin base0 <= wr_data; s_axi_bresp <= OKAY; end
                        LEN0:  begin len0 <= wr_data;  s_axi_bresp <= OKAY; end
                        BASE1: begin base1 <= wr_data; s_axi_bresp <= OKAY; end
                        LEN1:  begin len1 <= wr_data;  s_axi_bresp <= OKAY; end
                        default: s_axi_bresp <= SLVERR;
                    endcase
                end
            end
            if (validating) begin
                validating <= 0;
                s_axi_bvalid <= 1;
                s_axi_bresp <= legal && !active ? OKAY : SLVERR;
                start <= legal && !active;
                if (legal && !active) last_was_row <= row_mode;
            end

            if (s_axi_rvalid && s_axi_rready)
                s_axi_rvalid <= 0;
            if (s_axi_arvalid && s_axi_arready) begin
                s_axi_rvalid <= 1;
                s_axi_rresp <= OKAY;
                case (s_axi_araddr)
                    CMD:      s_axi_rdata <= {29'd0, fault && !start, done && !start, active};
                    ID:       s_axi_rdata <= ENABLE_ROW ? 32'h4b484331 : 32'h4b484231;
                    MODE:     s_axi_rdata <= {30'd0,row_mode,mode_dual};
                    BASE0:    s_axi_rdata <= base0;
                    LEN0:     s_axi_rdata <= len0;
                    BASE1:    s_axi_rdata <= base1;
                    LEN1:     s_axi_rdata <= len1;
                    CYCLES:   s_axi_rdata <= cycles;
                    BYTES0:   s_axi_rdata <= bytes0;
                    BYTES1:   s_axi_rdata <= bytes1;
                    CHECK0:   s_axi_rdata <= check0;
                    CHECK1:   s_axi_rdata <= check1;
                    FEATURES: s_axi_rdata <= ENABLE_ROW ? 3 : 1;
                    BLOCKS: begin
                        s_axi_rdata <= ENABLE_ROW ? {26'd0,blocks} : 0;
                        s_axi_rresp <= ENABLE_ROW ? OKAY : SLVERR;
                    end
                    default: begin
                        if (in_window && row_ready)
                            s_axi_rdata <= result_data;
                        else begin
                            s_axi_rdata <= 0;
                            s_axi_rresp <= SLVERR;
                        end
                    end
                endcase
            end
        end
    end
endmodule
