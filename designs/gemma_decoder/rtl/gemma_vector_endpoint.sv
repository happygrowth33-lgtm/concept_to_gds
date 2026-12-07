`timescale 1ns/1ps
`default_nettype none
// Walk the shaped FP32 buffers and feed the selected native vector operator.
module gemma_vector_endpoint (
    input wire clk, resetn,
    input wire cmd_valid, output wire cmd_ready,
    input wire [7:0] cmd_op,
    input wire [9:0] cmd_index,
    input wire [15:0] cmd_epoch, cmd_position,
    input wire [31:0] cmd_width, cmd_src0, cmd_src1, cmd_dst,
    output wire retire_valid, input wire retire_ready,
    output reg retire_fault,
    output reg [9:0] retire_index,
    output reg [15:0] retire_epoch, retire_position,
    output reg [31:0] retire_read_bytes, retire_write_bytes,
    output wire mem_valid, input wire mem_ready, output wire mem_write,
    output reg [31:0] mem_addr, output wire [127:0] mem_wdata,
    input wire rsp_valid, output wire rsp_ready,
    input wire rsp_error, input wire [127:0] rsp_data
);
    localparam [7:0] EMBED_SCALE=3, RMS=4, ROPE=8, Q_SCALE=9, ADD=12;
    localparam [3:0] IDLE=0, ISSUE=1, X_READ=2, X_ACK=3, A_READ=4, A_ACK=5,
                     B_READ=6, B_ACK=7, LOAD=8, OUT=9, WRITE=10, WRITE_ACK=11,
                     ABORT=12, DONE=13;
    reg [3:0] state;
    reg [7:0] op;
    reg [31:0] src0, src1, dest;
    reg [9:0] width;
    reg [7:0] group_index;
    reg [1:0] scalar_index;
    reg [127:0] x, a, b, outbuf;
    reg seen_done;
    wire [7:0] last_group = width[9:2] - 1'b1;
    wire need_coeff = op==RMS || op==ADD || (op==ROPE && group_index<32);
    wire [2:0] vector_op = op==RMS ? 3'd0 : op==ROPE ? 3'd1 :
                           op==ADD ? 3'd2 : op==EMBED_SCALE ? 3'd3 : 3'd4;
    wire vector_cmd_ready, vector_in_ready, vector_out_valid, vector_done, vector_error;
    wire [31:0] vector_output;
    wire [31:0] param_a = op==ROPE ?
        (scalar_index[1] ? b[scalar_index[0]*64 +: 32] : a[scalar_index[0]*64 +: 32]) :
        a[scalar_index*32 +: 32];
    wire [31:0] param_b = scalar_index[1] ?
        b[scalar_index[0]*64+32 +: 32] : a[scalar_index[0]*64+32 +: 32];

    assign cmd_ready=resetn && state==IDLE;
    assign retire_valid=resetn && state==DONE;
    assign mem_valid=resetn && (state==X_READ || state==A_READ || state==B_READ || state==WRITE);
    assign rsp_ready=resetn && (state==X_ACK || state==A_ACK || state==B_ACK || state==WRITE_ACK);
    assign mem_write=state==WRITE;
    assign mem_wdata=outbuf;
    always @* begin
        case (state)
            X_READ: mem_addr=src0 + {20'd0,group_index,4'd0};
            A_READ: mem_addr=src1 + (op==ROPE ? {19'd0,group_index,5'd0} : {20'd0,group_index,4'd0});
            B_READ: mem_addr=src1 + {19'd0,group_index,5'd0} + 16;
            default: mem_addr=dest + {20'd0,group_index,4'd0};
        endcase
    end

    gemma_vector_ops vector_unit(
        .clk(clk), .rst_n(resetn && state!=ABORT),
        .cmd_valid(state==ISSUE), .cmd_ready(vector_cmd_ready),
        .cmd_op(vector_op), .cmd_len(width),
        .in_valid(state==LOAD), .in_ready(vector_in_ready),
        .in_x(x[scalar_index*32 +: 32]), .in_a(need_coeff ? param_a : 32'd0),
        .in_b(op==ROPE && need_coeff ? param_b : 32'd0),
        .out_valid(vector_out_valid), .out_ready(state==OUT),
        .out_data(vector_output), .done(vector_done), .error(vector_error)
    );

    wire accept_shape = (cmd_op==RMS && (cmd_width==640 || cmd_width==256)) ||
                        ((cmd_op==ROPE || cmd_op==Q_SCALE) && cmd_width==256) ||
                        ((cmd_op==ADD || cmd_op==EMBED_SCALE) && cmd_width==640);
    always @(posedge clk) begin
        if (!resetn) begin
            state<=IDLE;
            retire_index<=0; retire_epoch<=0; retire_position<=0;
            retire_fault<=0; retire_read_bytes<=0; retire_write_bytes<=0;
            seen_done<=0;
        end else begin
            if (vector_done) seen_done<=1;
            if (vector_error) retire_fault<=1;
            case (state)
                IDLE: if (cmd_valid) begin
                    op<=cmd_op; width<=cmd_width[9:0];
                    src0<=cmd_src0; src1<=cmd_src1; dest<=cmd_dst;
                    retire_index<=cmd_index; retire_epoch<=cmd_epoch; retire_position<=cmd_position;
                    retire_fault<=0; retire_read_bytes<=0; retire_write_bytes<=0;
                    group_index<=0; scalar_index<=0; seen_done<=0;
                    if (!accept_shape || (cmd_src0[3:0]!=0 || cmd_src1[3:0]!=0 || cmd_dst[3:0]!=0)) begin
                        retire_fault<=1;
                        state<=DONE;
                    end else state<=ISSUE;
                end
                ISSUE: if (vector_cmd_ready) state<=X_READ;
                X_READ: if (mem_ready) state<=X_ACK;
                X_ACK: if (rsp_valid) begin
                    if (rsp_error) state<=ABORT;
                    else begin
                        x<=rsp_data; retire_read_bytes<=retire_read_bytes+16;
                        state<=need_coeff ? A_READ : LOAD;
                    end
                end
                A_READ: if (mem_ready) state<=A_ACK;
                A_ACK: if (rsp_valid) begin
                    if (rsp_error) state<=ABORT;
                    else begin
                        a<=rsp_data; retire_read_bytes<=retire_read_bytes+16;
                        state<=op==ROPE ? B_READ : LOAD;
                    end
                end
                B_READ: if (mem_ready) state<=B_ACK;
                B_ACK: if (rsp_valid) begin
                    if (rsp_error) state<=ABORT;
                    else begin
                        b<=rsp_data; retire_read_bytes<=retire_read_bytes+16;
                        state<=LOAD;
                    end
                end
                LOAD: if (vector_in_ready) begin
                    scalar_index<=scalar_index+1'b1;
                    if (scalar_index==3) begin
                        group_index<=group_index==last_group ? 8'd0 : group_index+1'b1;
                        state<=group_index==last_group ? OUT : X_READ;
                    end
                end
                OUT: if (vector_out_valid) begin
                    outbuf[scalar_index*32 +: 32]<=vector_output;
                    scalar_index<=scalar_index+1'b1;
                    if (scalar_index==3) state<=WRITE;
                end
                WRITE: if (mem_ready) state<=WRITE_ACK;
                WRITE_ACK: if (rsp_valid) begin
                    if (rsp_error) state<=ABORT;
                    else begin
                        retire_write_bytes<=retire_write_bytes+16;
                        if (group_index==last_group) begin
                            retire_fault<=retire_fault || !(seen_done || vector_done);
                            state<=DONE;
                        end else begin
                            group_index<=group_index+1'b1;
                            state<=OUT;
                        end
                    end
                end
                ABORT: begin retire_fault<=1; state<=DONE; end
                DONE: if (retire_ready) state<=IDLE;
                default: state<=IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
