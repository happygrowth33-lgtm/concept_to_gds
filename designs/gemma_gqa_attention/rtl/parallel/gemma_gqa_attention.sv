module gemma_gqa_attention(
    input wire clk,resetn,start,local_window,
    input wire [16:0] query_position,cache_first,input wire [17:0] cache_count,
    input wire in_valid,input wire [31:0] in_data,output wire in_ready,taking_kv,
    output reg [16:0] key_position,output wire out_valid,input wire out_ready,
    output wire [31:0] out_data,output wire [9:0] out_index,
    output reg done,fault,output reg [17:0] accepted_rows,
    output reg [31:0] active_cycles,kv_cycles,pv_cycles,cache_beats
);
    `include "gqa_states.vh"
    reg [4:0] state;
    reg [7:0] dim;
    reg [1:0] head,exp_rx;
    reg [3:0] step;
    reg [16:0] last;
    wire [16:0] first=local_window && query_position>511 ? query_position-511 : 0;
    wire [18:0] cache_end={2'b0,cache_first}+{1'b0,cache_count};
    assign in_ready=resetn && (state==QUERY || state==KV);
    assign taking_kv=state==KV;
    // Outputs from out-of-contract magnitude inputs can overflow the native
    // binary16 accumulator even when every input is finite.
    wire result_nonfinite=out_data[30:23]==8'hff;
    assign out_valid=resetn && state==OUT_SEND && !result_nonfinite;
    assign out_index={head,dim};
    wire q_push=in_ready && in_valid && state==QUERY;
    wire kv_push=in_ready && in_valid && state==KV;
    wire first_key=accepted_rows==0;
    wire [32:0] qrec,krec,vrec,exp_rec,one,div_result;
    wire [15:0] qhalf;
    fNToRecFN #(8,24) qr(in_data,qrec),onen(32'h3f800000,one);
    gqa_narrow qn(qrec,qhalf);
    reg [15:0] key1;
    (* ram_style="block" *) reg [15:0] vram[0:255];
    reg [15:0] value1;
    always @(posedge clk) begin
        if(kv_push)begin key1<=in_data[15:0];vram[dim]<=in_data[31:16];end
        value1<=vram[dim];
    end
    gqa_widen wk(key1,krec),wv(value1,vrec);
    wire [31:0] deltas[0:3],outs[0:3];
    wire [32:0] masses[0:3];
    wire exp_ready,exp_valid,div_ready,div_valid;
    wire [31:0] exp_value;
    `ifdef GQA_FOLDED_EXP
    kv_exp_neg_f32_folded exponent(
    `else
    kv_exp_neg_f32 exponent(
    `endif
        clk,!resetn,state==EXP_SEND,exp_ready,
        first_key ? 32'hff800000 : deltas[head],exp_valid,1'b1,exp_value);
    fNToRecFN #(8,24) exp_decode(exp_value,exp_rec);
    divSqrtRecFN_small #(8,24,0) divide(resetn,clk,1'b1,div_ready,state==DIV_SEND,
        1'b0,one,masses[head],3'b0,div_valid,,div_result,);
    // A synchronous read for the next scalar occurs only on a transfer.
    // Holding out_ready low repeatedly addresses the currently presented word.
    `ifdef GQA_OUTPUT_LOOKAHEAD
    wire [7:0] out_read_addr=(state==OUT_SEND && out_ready) ? dim+8'd1 : dim;
    `else
    wire [7:0] out_read_addr=dim;
    `endif
    for(genvar h=0;h<4;h=h+1)begin:lanes
        gqa_lane #(h) lane(clk,resetn,state,dim,head,step,q_push,kv_push,first_key,
            qhalf,krec,vrec,exp_rec,div_result,
            exp_valid && exp_rx==h,div_valid && head==h,out_read_addr,
            deltas[h],outs[h],masses[h]);
    end
    assign out_data=outs[head];
    always @(posedge clk) begin
        if(!resetn) begin state<=IDLE;done<=0;fault<=0;dim<=0;head<=0;step<=0;exp_rx<=0;
            accepted_rows<=0;active_cycles<=0;kv_cycles<=0;pv_cycles<=0;cache_beats<=0;end
        else begin
            done<=0;
            if(state!=IDLE)active_cycles<=active_cycles+1;
            if(state==KV || state==DOT_DRAIN)kv_cycles<=kv_cycles+1;
            if(state==PV || state==PV_DRAIN)pv_cycles<=pv_cycles+1;
            if(kv_push)cache_beats<=cache_beats+1;
            if(exp_valid)exp_rx<=exp_rx+1;
            case(state)
                IDLE:if(start)begin
                    fault<=0;dim<=0;head<=0;accepted_rows<=0;step<=0;exp_rx<=0;
                    active_cycles<=0;kv_cycles<=0;pv_cycles<=0;cache_beats<=0;
                    if(cache_first>first || {2'b0,query_position}>=cache_end || cache_end>131072)
                        begin done<=1;fault<=1;end
                    else begin key_position<=first;last<=query_position;state<=QUERY;end
                end
                QUERY:if(q_push)begin
                    if(qhalf[14:10]==31)begin state<=IDLE;fault<=1;done<=1;end
                    else begin dim<=dim+1;if(dim==255)begin head<=head+1;if(head==3)state<=KV;end end
                end
                KV:if(kv_push)begin
                    if(in_data[30:26]==31 || in_data[14:10]==31)begin state<=IDLE;fault<=1;done<=1;end
                    else begin dim<=dim+1;if(dim==255)begin state<=DOT_DRAIN;step<=0;end end
                end
                DOT_DRAIN:if(step==2)begin state<=REDUCE;step<=0;end else step<=step+1;
                REDUCE:if(step==14)begin state<=SCORE;step<=0;end else step<=step+1;
                SCORE:state<=DELTA;
                DELTA:begin head<=0;exp_rx<=0;state<=EXP_SEND;end
                EXP_SEND:if(exp_ready)begin head<=head+1;if(head==3)state<=EXP_WAIT;end
                EXP_WAIT:if(exp_valid && exp_rx==3)state<=MASS_MUL;
                MASS_MUL:begin state<=MASS_ADD;step<=0;end
                MASS_ADD:if(step==2)begin state<=PV;dim<=0;end else step<=step+1;
                PV:begin dim<=dim+1;if(dim==255)begin state<=PV_DRAIN;step<=0;end end
                PV_DRAIN:if(step==4)begin
                    accepted_rows<=accepted_rows+1;
                    if(key_position==last)begin head<=0;state<=DIV_SEND;end
                    else begin key_position<=key_position+1;dim<=0;state<=KV;end
                end else step<=step+1;
                DIV_SEND:if(div_ready)state<=DIV_WAIT;
                DIV_WAIT:if(div_valid)begin
                    head<=head+1;state<=head==3 ? OUT_READ : DIV_SEND;
                end
                OUT_READ:state<=OUT_SEND;
                OUT_SEND:if(result_nonfinite)begin state<=IDLE;done<=1;fault<=1;end
                else if(out_ready)begin
                    dim<=dim+1;
                    if(head==3 && dim==255)begin state<=IDLE;done<=1;end
                    else begin
                        if(dim==255)head<=head+1;
                        `ifdef GQA_OUTPUT_LOOKAHEAD
                        state<=OUT_SEND;
                        `else
                        state<=OUT_READ;
                        `endif
                    end
                end
                default:begin state<=IDLE;done<=1;fault<=1;end
            endcase
        end
    end
`ifdef FORMAL
    reg past_valid=0;
    always @(posedge clk)begin
        past_valid<=1;
        if (!past_valid) assume(!resetn);
        if(past_valid && $past(!resetn))begin
            assert(state==IDLE && !done && !fault && accepted_rows==0);
        end
        assert(!(in_ready && out_valid));
        if(!resetn)assert(!in_ready && !out_valid);
        if(past_valid && resetn && $past(resetn))begin
            if($past(out_valid && !out_ready))begin
                assert(state==OUT_SEND && $stable(out_index) && $stable(accepted_rows));
            end
            if($past(state==KV && !in_valid))begin
                assert(state==KV && $stable(dim) && $stable(key_position));
            end
            if($past(state==QUERY && !in_valid))begin
                assert(state==QUERY && $stable(dim) && $stable(head));
            end
            if($past(state!=IDLE)) begin
                assert(active_cycles==$past(active_cycles)+1);
                assert(cache_beats==$past(cache_beats)+$past(kv_push));
            end
            if($past(state==IDLE && start && (cache_first>first || {2'b0,query_position}>=cache_end || cache_end>131072)))
                assert(done && fault && state==IDLE);
        end
    end
`endif
endmodule
