// FFN-FIX1 byte gearbox: 16-byte beats in, 34-byte blocks out.
//
// 17 beats are 272 bytes, which is eight blocks, so the place of each beat in
// the block grid depends only on the beat index modulo 17. Even blocks are
// assembled in buffer A and odd blocks in buffer B. Every buffer byte has
// four static sources chosen by a registered 2-bit select, and a registered
// write enable. There is no fill count and no variable shift.
//
// Stream per command: 43 activation beats (20 blocks, 8 pad bytes), then
// rows x 680 weight bytes padded once to a beat. Both sections start at
// phase 0.
//
// Output: out_valid is high for one cycle per completed block. out_block is
// stable in that cycle only. There is no backpressure.
module ffn_gearbox34 (
    input  wire         clk,
    input  wire         resetn,
    input  wire         start,        // one cycle, only while the engine is idle
    input  wire [31:0]  rows,
    input  wire         s_valid,
    output wire         s_ready,
    input  wire [127:0] s_data,
    output reg          out_valid,
    output wire [271:0] out_block,
    output reg  [4:0]   out_index,    // block number within the row, 0 to 19
    output reg          out_act,      // block belongs to the activation section
    output reg          out_last,     // block 19
    output reg  [31:0]  beats_in
);
    localparam [6:0] ACT_LAST  = 7'd42;   // last activation beat, also the last beat of an even row
    localparam [6:0] PAIR_LAST = 7'd84;   // two rows are 85 beats

    // ---- input side: phase, position and the registered ready
    reg         in_open;
    reg         in_act;
    reg [6:0]   pos;
    reg [16:0]  ph;                       // one-hot beat index modulo 17
    reg [31:0]  in_rows;
    assign s_ready = in_open;
    wire accept    = s_valid && in_open;
    wire row_end   = pos == ACT_LAST || pos == PAIR_LAST;

    // ---- static steering decoded from the phase
    reg [67:0] we_n;                      // {B[33:0], A[33:0]} byte write enables
    reg [1:0]  sel_a_n, sel_b_n;          // which of the four blocks of that buffer
    reg        fin_n, finbuf_n;
    integer p, b;
    // Period byte number to the 2-bit block select of its buffer.
    function [1:0] pair_of;
        input integer n;
        integer block;
        begin
            block = (n / 34) % 8;
            pair_of = block[2:1];
        end
    endfunction
    always @* begin
        we_n = 68'd0;
        sel_a_n = 2'd0;
        sel_b_n = 2'd0;
        fin_n = 1'b0;
        finbuf_n = 1'b0;
        for (p = 0; p < 17; p = p + 1) begin
            if (ph[p]) begin
                // Byte b of this beat is byte 16p + b of the 272-byte period:
                // block (16p + b) / 34, buffer = block parity, select = block / 2.
                for (b = 0; b < 16; b = b + 1) begin
                    we_n[(((16 * p + b) / 34) % 2) * 34 + (16 * p + b) % 34] = 1'b1;
                    if (((16 * p + b) / 34) % 2 == 0)
                        sel_a_n = sel_a_n | pair_of(16 * p + b);
                    else
                        sel_b_n = sel_b_n | pair_of(16 * p + b);
                end
                if ((16 * p) % 34 + 16 >= 34) begin
                    fin_n = 1'b1;
                    if (((16 * p) / 34) % 2 == 1)
                        finbuf_n = 1'b1;
                end
            end
        end
    end

    // ---- stage register, local to the buffers
    reg         st_valid;
    reg [127:0] st_data;
    (* max_fanout = 24 *) reg [67:0] st_we;
    (* max_fanout = 48 *) reg [1:0]  st_sel_a, st_sel_b;
    reg         st_fin, st_finbuf, st_act;

    // ---- block buffers
    reg [271:0] buf_a, buf_b;
    reg         out_sel;
    reg [4:0]   index;
    assign out_block = out_sel ? buf_b : buf_a;

    always @(posedge clk) begin
        if (!resetn) begin
            in_open <= 1'b0;
            in_act <= 1'b0;
            pos <= 7'd0;
            ph <= 17'd1;
            in_rows <= 32'd0;
            st_valid <= 1'b0;
            st_we <= 68'd0;
            out_valid <= 1'b0;
            index <= 5'd0;
            beats_in <= 32'd0;
        end else begin
            // input side
            if (start) begin
                in_open <= 1'b1;
                in_act <= 1'b1;
                pos <= 7'd0;
                ph <= 17'd1;
                in_rows <= rows;
                index <= 5'd0;
                beats_in <= 32'd0;
            end else if (accept) begin
                beats_in <= beats_in + 32'd1;
                ph <= {ph[15:0], ph[16]};
                pos <= pos + 7'd1;
                if (in_act) begin
                    if (pos == ACT_LAST) begin
                        in_act <= 1'b0;
                        pos <= 7'd0;
                        ph <= 17'd1;
                        if (in_rows == 32'd0)
                            in_open <= 1'b0;
                    end
                end else begin
                    if (pos == PAIR_LAST)
                        pos <= 7'd0;
                    if (row_end) begin
                        in_rows <= in_rows - 32'd1;
                        if (in_rows == 32'd1)
                            in_open <= 1'b0;
                    end
                end
            end

            // stage
            st_valid <= accept;
            st_we <= accept ? we_n : 68'd0;

            // block hand-off
            out_valid <= st_valid && st_fin;
            if (st_valid && st_fin && !start)
                index <= index == 5'd19 ? 5'd0 : index + 5'd1;
        end

        if (accept) begin
            st_data <= s_data;
            st_sel_a <= sel_a_n;
            st_sel_b <= sel_b_n;
            st_fin <= fin_n;
            st_finbuf <= finbuf_n;
            st_act <= in_act;
        end

        out_sel <= st_finbuf;
        out_act <= st_act;
        out_index <= index;
        out_last <= index == 5'd19;
    end

    // Buffer x (0 = A, 1 = B), byte q, select s holds byte (34 * (2s + x) + q) mod 16
    // of the beat that carries it. One 4:1 mux and one enable per byte.
    genvar x, q;
    generate
        for (x = 0; x < 2; x = x + 1) begin : bank
            for (q = 0; q < 34; q = q + 1) begin : byte_q
                wire [1:0] s = x ? st_sel_b : st_sel_a;
                reg  [7:0] d;
                always @* begin
                    case (s)
                        2'd0: d = st_data[8 * ((34 * (0 + x) + q) % 16) +: 8];
                        2'd1: d = st_data[8 * ((34 * (2 + x) + q) % 16) +: 8];
                        2'd2: d = st_data[8 * ((34 * (4 + x) + q) % 16) +: 8];
                        default: d = st_data[8 * ((34 * (6 + x) + q) % 16) +: 8];
                    endcase
                end
                if (x == 0) begin : a
                    always @(posedge clk) if (st_we[q]) buf_a[8 * q +: 8] <= d;
                end else begin : b
                    always @(posedge clk) if (st_we[34 + q]) buf_b[8 * q +: 8] <= d;
                end
            end
        end
    endgenerate
endmodule
