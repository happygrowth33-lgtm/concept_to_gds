`default_nettype none
// Option, not integrated: sequential write-burst coalescer for the HP0 local transport.
//
// Accepts aligned 16-byte writes in order. Writes to consecutive addresses are held
// (at most 16, never across a 4 KiB boundary) and sent as one AXI INCR burst. A write
// that does not extend the held run waits until the run has been sent, so memory
// always receives writes in acceptance order. The caller must
//   * not start a read while probe_block is high for that read's 256-byte line,
//   * assert drain and wait for empty before retiring the command,
//   * treat error (sticky until error_clear) as a fault of the command.
// One AXI write transaction outstanding at a time. Fixed zero ID.
module gemma_write_coalescer (
    input  wire clk, reset,
    input  wire wr_valid, output wire wr_ready,
    input  wire [31:0] wr_addr, input wire [127:0] wr_data,
    input  wire drain, output wire empty,
    input  wire [23:0] probe_tag, output wire probe_block,
    output reg  error, input wire error_clear,
    output wire m_axi_awvalid, input wire m_axi_awready, output wire [31:0] m_axi_awaddr,
    output wire [7:0] m_axi_awlen,
    output wire m_axi_wvalid, input wire m_axi_wready, output wire [127:0] m_axi_wdata,
    output wire m_axi_wlast,
    input  wire m_axi_bvalid, output wire m_axi_bready, input wire [1:0] m_axi_bresp
);
    localparam FILL=0, AW=1, W=2, B=3;
    reg [1:0] state;
    reg [31:0] base;
    reg [4:0] count, sent;                       // count 0..16
    (* ram_style="distributed" *) reg [127:0] held [0:15];
    wire [31:0] next_addr = base + {23'd0, count, 4'd0};
    wire aligned = wr_addr[3:0] == 0;
    wire extends = count != 0 && count != 16 && wr_addr == next_addr && wr_addr[11:0] != 0;
    wire takes = state == FILL && aligned && (count == 0 || extends);
    wire must_send = count != 0 && (drain || count == 16 || (wr_valid && !extends));
    wire [31:0] last_addr = base + {23'd0, count - 5'd1, 4'd0};

    assign wr_ready = !reset && takes;
    assign empty = state == FILL && count == 0;
    // Block a read of any line touched by held or in-flight writes; in flight blocks every read.
    assign probe_block = state != FILL ||
                         (count != 0 && probe_tag >= base[31:8] && probe_tag <= last_addr[31:8]);
    assign m_axi_awvalid = !reset && state == AW;
    assign m_axi_awaddr = base;
    assign m_axi_awlen = {3'd0, count - 5'd1};
    assign m_axi_wvalid = !reset && state == W;
    assign m_axi_wdata = held[sent[3:0]];
    assign m_axi_wlast = sent + 5'd1 == count;
    assign m_axi_bready = !reset && state == B;

    always @(posedge clk) begin
        if (wr_valid && wr_ready) held[count[3:0]] <= wr_data;
        if (reset) begin
            state <= FILL; count <= 0; sent <= 0; error <= 0;
        end else begin
            if (error_clear) error <= 0;
            case (state)
            FILL: begin
                if (wr_valid && takes) begin
                    if (count == 0) base <= wr_addr;
                    count <= count + 5'd1;
                end else if (must_send) begin
                    sent <= 0; state <= AW;
                end
            end
            AW: if (m_axi_awready) state <= W;
            W: if (m_axi_wready) begin
                sent <= sent + 5'd1;
                if (m_axi_wlast) state <= B;
            end
            B: if (m_axi_bvalid) begin
                if (m_axi_bresp != 0) error <= 1;
                count <= 0; sent <= 0; state <= FILL;
            end
            endcase
        end
    end
`ifdef FORMAL
`include "coalescer_props.vh"
`endif
endmodule
`default_nettype wire
