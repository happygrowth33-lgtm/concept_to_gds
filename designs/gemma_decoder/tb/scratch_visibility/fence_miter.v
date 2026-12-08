// Finite semantics over one aligned burst of sixteen full-strobe scratch words.
// A legal responder accepts every W and rejects a burst containing a bad word.
// A failed transaction in this responder makes no DDR update. No probes/retries.
module fence_miter(input [3:0] first_bad_a,first_bad_b,input [4:0] guessed_good,
                   input bad_exists,output [15:0] strict_mask_a,strict_mask_b,
                   output [15:0] burst_visible,output [4:0] strict_count_a,strict_count_b,
                   output [1:0] burst_bresp_a,burst_bresp_b,
                   output observation_equal, ambiguity_proof, singleton_proof, lossless_burst);
    wire [15:0] write_through_mask;
    wire [15:0] individually_acked;
    wire [3:0] merged_awlen = 15;
    wire [15:0] accepted_w = 16'hffff;
    genvar i;
    for(i=0;i<16;i=i+1) begin : word
        // The original master stops after its first NACK.
        assign strict_mask_a[i]=!bad_exists || i<first_bad_a;
        assign strict_mask_b[i]=!bad_exists || i<first_bad_b;
        // Independently unrolled ordered mirror updates from the real single-beat B.
        wire current_fails=bad_exists && i==first_bad_a;
        if(i==0) assign individually_acked[i]=!current_fails;
        else assign individually_acked[i]=individually_acked[i-1] && !current_fails;
        assign write_through_mask[i]=individually_acked[i];
    end
    assign strict_count_a=bad_exists ? {1'b0,first_bad_a}:5'd16;
    assign strict_count_b=bad_exists ? {1'b0,first_bad_b}:5'd16;
    assign burst_visible=bad_exists ? 16'b0:accepted_w;
    assign burst_bresp_a=bad_exists ? 2'b10:2'b00;
    assign burst_bresp_b=bad_exists ? 2'b10:2'b00;
    assign observation_equal={merged_awlen,accepted_w,burst_bresp_a}==
                             {merged_awlen,accepted_w,burst_bresp_b};
    // Any deterministic same-observation reporter produces the same value in both worlds.
    assign ambiguity_proof=!bad_exists || first_bad_a==first_bad_b ||
                           (observation_equal && strict_mask_a!=strict_mask_b &&
                            (guessed_good!=strict_count_a || guessed_good!=strict_count_b));
    assign singleton_proof=write_through_mask==strict_mask_a;
    assign lossless_burst=burst_visible==strict_mask_a;
endmodule
