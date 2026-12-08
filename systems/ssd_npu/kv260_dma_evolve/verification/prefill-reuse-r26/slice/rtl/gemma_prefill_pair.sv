module gemma_prefill_pair #(parameter PAIR=1) (
    input wire clk, reset,
    output wire req_valid, input wire req_ready, output wire req_weight,
    output wire [31:0] req_addr, output wire [7:0] req_beats,
    input wire in_valid, output wire in_ready, input wire [127:0] in_data,
    output wire out_valid, input wire out_ready, output wire [31:0] out_addr,
    output reg [127:0] out_data, output wire done
);
    localparam REQ_A=0, READ_A=1, REQ_W=2, READ_W=3, PRIME=4, ISSUE=5, WAIT_ROW=6, WRITE=7, FINISH=8;
    reg [3:0] state;
    reg position;
    reg [1:0] group_no, row_no;
    reg [4:0] block_no;
    reg [6:0] load_index;
    reg [1:0] beats_left;
    reg [127:0] older, recent;
    wire [383:0] window = {in_data,recent,older};
    // Consecutive 34-byte blocks start at 0, 2, ..., 14 in the oldest beat.
    wire [271:0] complete_block = window[load_index[2:0]*16 +: 272];
    (* ram_style="block" *) reg [271:0] weights [0:79];
    (* ram_style="block" *) reg [271:0] activations [0:(PAIR ? 39 : 19)];
    wire [5:0] activation_base = (PAIR && position) ? 20 : 0;
    assign req_valid = !reset && (state==REQ_A || state==REQ_W);
    assign req_weight = state==REQ_W;
    localparam [31:0] WEIGHT_BASE=32'h01000000 + 3133440, ACT_BASE=32'h30000000, OUT_BASE=32'h38000000;
    assign req_addr = req_weight ? WEIGHT_BASE + group_no*2720 : ACT_BASE + position*688;
    assign req_beats = req_weight ? 170 : 43;
    assign in_ready = !reset && (state==READ_A || state==READ_W);
    assign out_valid = !reset && state==WRITE;
    assign out_addr = OUT_BASE + position*8192 + group_no*16;
    assign done = !reset && state==FINISH;

    wire lane_ready, result_valid;
    wire [31:0] result;
    reg [271:0] w_q, a_q;
    wire drive = !reset && state==ISSUE;
    wire read_next = drive && lane_ready && block_no!=19;
    wire [4:0] read_block = read_next ? block_no+1'b1 : block_no;
    always @(posedge clk) begin
        if (state==PRIME || read_next) begin
            w_q <= weights[row_no*20 + read_block];
            a_q <= activations[activation_base + read_block];
        end
        if (in_ready && in_valid && beats_left==1) begin
            if (state==READ_W) weights[load_index] <= complete_block;
            else activations[activation_base + load_index] <= complete_block;
        end
    end
    gemma_q8_exact lane(.clk(clk),.rst(reset),.in_valid(drive),.in_ready(lane_ready),
        .in_last(block_no==19),.weight_block(w_q),.activation_block(a_q),
        .out_valid(result_valid),.out_ready(!reset && state==WAIT_ROW),.out_f32(result));

    always @(posedge clk) begin
        if (reset) begin
            state<=REQ_A; position<=0; group_no<=0; row_no<=0; block_no<=0;
        end else case (state)
            REQ_A,REQ_W: if(req_ready) begin
                state<=req_weight ? READ_W : READ_A;
                load_index<=0; beats_left<=3;
            end
            READ_A,READ_W: if(in_valid) begin
                older<=recent; recent<=in_data;
                if(beats_left!=1) beats_left<=beats_left-1'b1;
                else begin
                    load_index<=load_index+1'b1;
                    beats_left<=load_index[2:0]==7 ? 3 : 2;
                    if(state==READ_A && load_index==19) begin
                        if(PAIR && !position) begin position<=1; state<=REQ_A; end
                        else begin
                            if(PAIR) position<=0;
                            state<=REQ_W;
                        end
                    end
                    if(state==READ_W && load_index==79) state<=PRIME;
                end
            end
            PRIME: state<=ISSUE;
            ISSUE: if(lane_ready) begin
                if(block_no==19) begin block_no<=0; state<=WAIT_ROW; end
                else block_no<=block_no+1'b1;
            end
            WAIT_ROW: if(result_valid) begin
                out_data[row_no*32+:32]<=result;
                if(row_no==3) begin row_no<=0; state<=WRITE; end
                else begin row_no<=row_no+1'b1; state<=PRIME; end
            end
            WRITE: if(out_ready) begin
                if(PAIR && !position) begin position<=1; state<=PRIME; end
                else if(group_no!=3) begin
                    group_no<=group_no+1'b1;
                    if(PAIR) position<=0;
                    state<=REQ_W;
                end else if(!PAIR && !position) begin
                    position<=1; group_no<=0; state<=REQ_A;
                end else state<=FINISH;
            end
            FINISH: state<=FINISH;
            default: state<=REQ_A;
        endcase
    end
`ifdef FORMAL
    reg past_valid=0;
    always @(posedge clk) begin
        past_valid<=1;
        if(past_valid && !reset) assert(block_no<20);
        if(past_valid && !reset && !$past(reset)) begin
            if($past(out_valid && !out_ready)) begin
                assert(out_valid); assert($stable(out_addr)); assert($stable(out_data));
            end
            if($past(req_valid && !req_ready)) begin
                assert(req_valid); assert($stable(req_addr)); assert($stable(req_beats));
            end
            if($past(in_ready && !in_valid)) begin
                assert($stable(load_index)); assert($stable(beats_left));
            end
            if(state==ISSUE) assert(block_no<20);
        end
    end
`endif
endmodule
