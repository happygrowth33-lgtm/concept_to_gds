`timescale 1ns/1ps
`default_nettype none

// WB-2/WB-3: copy the dense (row, token) Q24.40 results to DDR over a 128-bit
// AXI4 write channel, with one burst outstanding. The result store has one
// registered read port: rd_data follows rd_en by one clock and holds until the
// next rd_en. AW and W are launched independently of each other's READY.
// The caller validates the descriptor before pulsing start.
module pfl_result_dma (
    input  wire         clk,
    input  wire         resetn,

    input  wire         clear,         // new accepted command; only while idle
    input  wire         start,         // one-clock pulse
    input  wire [31:0]  base_addr,     // 16-byte aligned
    input  wire [15:0]  total_results, // rows * batch, 1..32768
    input  wire         last_word_4bytes, // high four bytes of final 64-bit container are padding
    input  wire [3:0]   batch,         // 1..8
    output reg          done,          // one-clock pulse after the final B
    output reg          error,         // sticky until clear
    output reg  [31:0]  bytes_written,
    output reg  [31:0]  responses,

    output wire         rd_en,
    output reg  [11:0]  rd_row,
    output reg  [2:0]   rd_token,
    input  wire [63:0]  rd_data,

    output reg  [31:0]  m_axi_awaddr,
    output reg  [7:0]   m_axi_awlen,
    output wire         m_axi_awvalid,
    input  wire         m_axi_awready,
    output reg  [127:0] m_axi_wdata,
    output reg  [15:0]  m_axi_wstrb,
    output reg          m_axi_wlast,
    output wire         m_axi_wvalid,
    input  wire         m_axi_wready,
    input  wire [1:0]   m_axi_bresp,
    input  wire         m_axi_bvalid,
    output wire         m_axi_bready
);
    localparam [1:0] IDLE = 0, PREPARE = 1, DATA = 2, RESPONSE = 3;
    // Within DATA: read low word, read high word, load W, wait for AW and W.
    localparam [1:0] READ_LO = 0, READ_HI = 1, LOAD = 2, DRAIN = 3;

    reg [1:0] state, phase;
    reg       awvalid_q, wvalid_q;
    reg [31:0] next_addr;
    reg [15:0] results_left;   // not yet loaded into the W register
    reg [4:0]  beats_left;     // not yet loaded in the current burst
    reg [63:0] low_word;

    assign m_axi_awvalid = resetn && awvalid_q;
    assign m_axi_wvalid  = resetn && wvalid_q;
    assign m_axi_bready  = resetn && state == RESPONSE;

    // At most 16 beats, never crossing a 4 KiB page.
    wire [15:0] beats_needed = (results_left + 16'd1) >> 1;
    wire [8:0]  beats_to_4k = 9'd256 - {1'b0,next_addr[11:4]};
    wire [4:0]  page_cap = beats_to_4k < 9'd16 ? beats_to_4k[4:0] : 5'd16;
    wire [4:0]  burst_beats = beats_needed < {11'd0,page_cap} ? beats_needed[4:0] : page_cap;

    wire single = results_left == 16'd1;
    wire w_free = !wvalid_q || m_axi_wready;
    wire load = state == DATA && phase == LOAD && w_free;
    assign rd_en = (state == DATA && phase == READ_LO) ||
                   (state == DATA && phase == READ_HI && !single) ||
                   (load && beats_left != 5'd1);

    wire w_fire = m_axi_wvalid && m_axi_wready;
    wire b_fire = m_axi_bvalid && m_axi_bready;

    always @(posedge clk) begin
        if (!resetn) begin
            state <= IDLE;
            phase <= READ_LO;
            awvalid_q <= 0;
            wvalid_q <= 0;
            next_addr <= 0;
            results_left <= 0;
            beats_left <= 0;
            low_word <= 0;
            rd_row <= 0;
            rd_token <= 0;
            done <= 0;
            error <= 0;
            bytes_written <= 0;
            responses <= 0;
            m_axi_awaddr <= 0;
            m_axi_awlen <= 0;
            m_axi_wdata <= 0;
            m_axi_wstrb <= 0;
            m_axi_wlast <= 0;
        end else begin
            done <= 0;
            if (clear) begin
                error <= 0;
                bytes_written <= 0;
                responses <= 0;
            end
            if (awvalid_q && m_axi_awready) awvalid_q <= 0;
            if (w_fire) begin
                wvalid_q <= 0;
                bytes_written <= bytes_written + (m_axi_wstrb[12] ? 32'd16 : m_axi_wstrb[8] ? 32'd12 :
                                      m_axi_wstrb[4] ? 32'd8 : 32'd4);
            end
            if (rd_en) begin
                if ({1'b0,rd_token} + 4'd1 == batch) begin
                    rd_token <= 0;
                    rd_row <= rd_row + 1'b1;
                end else begin
                    rd_token <= rd_token + 1'b1;
                end
            end

            case (state)
                IDLE: if (start) begin
                    next_addr <= base_addr;
                    results_left <= total_results;
                    rd_row <= 0;
                    rd_token <= 0;
                    state <= PREPARE;
                end
                PREPARE: begin
                    m_axi_awaddr <= next_addr;
                    m_axi_awlen <= {3'd0,burst_beats} - 8'd1;
                    awvalid_q <= 1;
                    beats_left <= burst_beats;
                    next_addr <= next_addr + {23'd0,burst_beats,4'd0};
                    phase <= READ_LO;
                    state <= DATA;
                end
                DATA: case (phase)
                    READ_LO: phase <= READ_HI;
                    READ_HI: begin
                        low_word <= rd_data;
                        phase <= LOAD;
                    end
                    LOAD: if (w_free) begin
                        // On an odd tail rd_data still holds the low word;
                        // zero the disabled upper lanes.
                        m_axi_wdata <= single ? {64'd0,low_word} : {rd_data,low_word};
                        m_axi_wstrb <= single ? (last_word_4bytes ? 16'h000f : 16'h00ff) :
                                     (last_word_4bytes && results_left == 2 ? 16'h0fff : 16'hffff);
                        m_axi_wlast <= beats_left == 5'd1;
                        wvalid_q <= 1;
                        results_left <= results_left - (single ? 16'd1 : 16'd2);
                        beats_left <= beats_left - 1'b1;
                        phase <= beats_left == 5'd1 ? DRAIN : READ_HI;
                    end
                    DRAIN: if (w_free && (!awvalid_q || m_axi_awready))
                        state <= RESPONSE;
                endcase
                RESPONSE: if (b_fire) begin
                    responses <= responses + 1'b1;
                    if (m_axi_bresp != 2'b00 || results_left == 0) begin
                        error <= m_axi_bresp != 2'b00;
                        done <= 1;
                        state <= IDLE;
                    end else begin
                        state <= PREPARE;
                    end
                end
            endcase
        end
    end
endmodule
`default_nettype wire
