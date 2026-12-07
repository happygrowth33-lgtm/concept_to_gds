module gqa_lane #(parameter HEAD=0)(
    input clk, resetn,input [4:0] state, input [7:0] dim,input [1:0] head,
    input [3:0] step, input q_push, kv_push, first_key, input [15:0] query_half,
    input [32:0] common_key,common_v,exp_result,inverse_in,
    input exp_write,inverse_write, input [7:0] out_dim,
    output [31:0] delta_ieee,out_data,output reg [32:0] mass
);
    `include "gqa_states.vh"
    wire [32:0] one;
    fNToRecFN #(8,24) const1(32'h3f800000,one);
    (* ram_style="block" *) reg [15:0] qram[0:255];
    (* ram_style="block" *) reg [15:0] accram[0:255];
    reg [15:0] q_r,acc_r;
    always @(posedge clk) begin
        q_r<=qram[dim];
        if(q_push && head==HEAD) qram[dim]<=query_half;
        acc_r<=accram[(state==OUT_READ || state==OUT_SEND) ? out_dim : dim];
    end
    wire [32:0] qwide,accwide;
    gqa_widen wq(q_r,qwide), wa(acc_r,accwide);
    reg [32:0] buckets[0:15], reduced[0:3], left, right, pair0, score, maximum;
    reg [32:0] delta,alpha,beta,inverse,product,dot_addend;
    reg [3:0] dot_addr1,dot_addr2;
    reg zero_bucket1,dot_valid1,dot_valid2,raise;
    wire [31:0] score_ieee,max_ieee;
    recFNToFN #(8,24) ds(score,score_ieee),dm(maximum,max_ieee),dd(delta,delta_ieee);
    function automatic [31:0] ordered(input [31:0] x);
        ordered=x[30:0]==0 ? 32'h80000000 : (x[31] ? ~x : {1'b1,x[30:0]});
    endfunction
    reg [32:0] ma,mb,aa,ab;
    reg addsub;
    wire [32:0] mul_out,add_out;
    mulRecFN #(8,24) mult(1'b1,ma,mb,3'b0,mul_out,);
    addRecFN #(8,24) adder(1'b1,addsub,aa,ab,3'b0,add_out,);
    always @* begin
        ma=qwide; mb=common_key; aa=product; ab=dot_addend; addsub=0;
        if (state==REDUCE) begin
            if (step<12) begin
                case((step%3))
                    0: begin aa=buckets[(step/3)]; ab=buckets[8+(step/3)]; end
                    1: begin aa=buckets[4+(step/3)]; ab=buckets[12+(step/3)]; end
                    default: begin aa=left;ab=right;end
                endcase
            end else if (step==12) begin aa=reduced[0];ab=reduced[1];end
            else if (step==13) begin aa=reduced[2];ab=reduced[3];end
            else if (step==14) begin aa=pair0;ab=right;end
            else begin aa=left;ab=right;end
        end
        if (state==DELTA) begin aa=raise?maximum:score;ab=raise?score:maximum;addsub=1;end
        if (state==PV || state==PV_DRAIN) begin ma=first_key?33'b0:accwide;mb=alpha;end
        if (state==OUT_SEND) begin ma=accwide;mb=inverse;end
    end
    recFNToFN #(8,24) output_cast(mul_out,out_data);
    wire [15:0] scaled_half,result_half;
    gqa_narrow narrow_scaled(mul_out,scaled_half);
    reg [15:0] scaled1;
    reg [32:0] v1;
    wire [32:0] scaled_wide,pv_out;
    gqa_widen ws(scaled1,scaled_wide);
    // The A53 native compiler contracts S*ms+vs at 0x615e0. Share
    // the PV fused lane while its dimension pipeline is idle.
    wire mass_issue=state==MASS_MUL;
    gqa_fma_pipe pv_fma(clk,mass_issue?(first_key?33'b0:mass):v1,
                        mass_issue?alpha:beta,mass_issue?beta:scaled_wide,pv_out);
    gqa_narrow final_half(pv_out,result_half);
    reg [4:0] pv_valid;
    reg [7:0] pv_addr[0:4];
    integer j;
    always @(posedge clk) begin
        if (!resetn) begin pv_valid<=0;dot_valid1<=0;dot_valid2<=0;end
        else begin
            dot_valid1<=kv_push; dot_valid2<=dot_valid1;
            pv_valid<={pv_valid[3:0],state==PV};
        end
        dot_addr1<=dim[3:0]; zero_bucket1<=dim<16;
        dot_addr2<=dot_addr1;
        if(dot_valid1) begin product<=mul_out;dot_addend<=zero_bucket1?33'b0:buckets[dot_addr1];end
        if(dot_valid2) buckets[dot_addr2]<=add_out;
        if(state==REDUCE) begin
            if(step<12) begin
                if((step%3)==0)left<=add_out;
                if((step%3)==1)right<=add_out;
                if((step%3)==2)reduced[(step/3)]<=add_out;
            end else if(step==12)pair0<=add_out;
            else if(step==13)right<=add_out;
            else if(step==14)score<=add_out;
        end
        if(state==SCORE)raise<=first_key || ordered(score_ieee)>ordered(max_ieee);
        if(state==DELTA)begin
            delta<=add_out;
            if(raise)maximum<=score;
        end
        if(exp_write)begin
            alpha<=first_key?33'b0:(raise?exp_result:one);
            beta<=raise?one:exp_result;
        end
        if(state==MASS_ADD && step==2)mass<=pv_out;
        if(inverse_write)inverse<=inverse_in;
        pv_addr[0]<=dim;
        for(j=1;j<5;j=j+1)pv_addr[j]<=pv_addr[j-1];
        scaled1<=scaled_half;v1<=common_v;
        if(pv_valid[4])accram[pv_addr[4]]<=result_half;
    end
`ifdef GQA_TRACE
    wire [31:0] mass_ieee,alpha_ieee,beta_ieee;
    recFNToFN #(8,24) tr_mass(mass,mass_ieee),tr_a(alpha,alpha_ieee),tr_b(beta,beta_ieee);
    always @(posedge clk) if (resetn && pv_valid[4])begin
        if(pv_addr[4]==0) $display("STATE %0d %08x %08x %08x %08x %08x", HEAD,score_ieee,max_ieee,alpha_ieee,beta_ieee,mass_ieee);
        $display("ACC %0d %0d %04x",HEAD,pv_addr[4],result_half);
    end
`endif
endmodule
