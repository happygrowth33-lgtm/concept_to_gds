module gemma_prefill_pair_tb #(parameter PAIR=1);
    reg clk=0,reset=1,req_ready=0,in_valid=0,out_ready=0;
    reg [127:0] in_data=0;
    wire req_valid,req_weight,in_ready,out_valid,done;
    wire [31:0] req_addr,out_addr; wire [7:0] req_beats; wire [127:0] out_data;
    gemma_prefill_pair #(.PAIR(PAIR)) dut(.*);
    reg [127:0] weights[0:679], acts[0:85], native[0:7];
    localparam [31:0] WBASE=32'h01000000+3133440, ABASE=32'h30000000, OBASE=32'h38000000;
    integer cycle=0, compute_cycles=0, requests=0, results=0, a_beats=0, w_beats=0, bursts=0;
    integer req_wait=0, src_wait=0, dst_wait=0, expected_req, group_id,pos;
    integer todo=0, index=0, burst_left=0, latency=0, hold_req=0, hold_out=0, hole=0;
    integer mode, mutant, i, q, left, underfeeds=0, lane_inputs=0, lane_results=0, ram_loads=0;
    reg weight; reg [31:0] addr; reg [127:0] held_out; reg [31:0] held_addr;
    reg pending_req=0,pending_out=0; reg [7:0] held_len;
    task tick; begin #2; clk=1; #2; clk=0; #2; end endtask
    initial begin
        if (!$value$plusargs("mode=%d",mode)) mode=0;
        if (!$value$plusargs("mutant=%d",mutant)) mutant=0;
        $readmemh("weights.hex",weights); $readmemh("activation.hex",acts); $readmemh("native.hex",native);
        if(mutant==1) weights[0][23:16]=weights[0][23:16]^8'h7f;
        tick; tick; reset=0;
        while(!done && cycle<30000) begin
            req_ready=0; in_valid=0; out_ready=0; #1;
            if(pending_req && (!req_valid || req_addr!==held_addr || req_beats!==held_len))
                $fatal(1,"request changed under stall");
            if(pending_out && (!out_valid || out_data!==held_out)) $fatal(1,"payload changed under stall");
            pending_req=0; pending_out=0;
            if(todo>0) begin
                if(burst_left==0) begin
                    // Consecutive aligned payloads. Split the range at both 16 beats and 4 KiB.
                    left=(4096-((addr+index*16)&4095))/16;
                    burst_left=todo<16 ? todo : 16;
                    if(left<burst_left) burst_left=left;
                    bursts=bursts+1; latency=6;
                end
                if(latency>0) begin src_wait=src_wait+1; latency=latency-1; end
                else if(mode!=0 && todo==1 && hole<31) begin
                    src_wait=src_wait+1; hole=hole+1;
                    if(hole==31) underfeeds=underfeeds+1;
                    if(!in_ready || req_valid || out_valid) $fatal(1,"underfeed advanced incomplete input");
                end else if(mode!=0 && cycle%7==2) src_wait=src_wait+1;
                else begin
                    in_valid=1;
                    in_data=weight ? weights[(addr-WBASE)/16+index] : acts[(addr-ABASE)/16+index];
                    #1;
                    if(in_ready) begin
                        if(weight) w_beats=w_beats+1; else a_beats=a_beats+1;
                        todo=todo-1; index=index+1; burst_left=burst_left-1;
                        if(dut.beats_left==1) ram_loads=ram_loads+1;
                    end
                end
            end else if(req_valid) begin
                if(PAIR) begin expected_req=requests>=2; pos=requests; group_id=requests-2; end
                else begin expected_req=requests%5!=0; pos=requests/5; group_id=requests%5-1; end
                if(req_weight!==expected_req[0] || req_beats!==(expected_req?170:43) ||
                   req_addr!==(expected_req?WBASE+2720*group_id:ABASE+688*pos))
                    $fatal(1,"unexpected read schedule %d",requests);
                if(hold_req<(mode!=0?5:0)) begin
                    held_addr=req_addr; held_len=req_beats; pending_req=1; hold_req=hold_req+1; req_wait=req_wait+1;
                end else begin
                    req_ready=1; todo=req_beats; addr=req_addr; weight=req_weight;
                    index=0; hole=0; hold_req=0; requests=requests+1;
                end
            end
            if(out_valid) begin
                pos=PAIR ? results%2 : results/4; group_id=PAIR ? results/2 : results%4;
                if(out_addr!==OBASE+pos*8192+group_id*16) $fatal(1,"output address %08x",out_addr);
                q=(mutant==2 ? (1-pos) : pos)*4+group_id;
                if(out_data!==native[q]) $fatal(1,"native F32 mismatch pos=%0d group=%0d got=%032h expected=%032h",pos,group_id,out_data,native[q]);
                if(hold_out<(mode!=0?39:4)) begin
                    pending_out=1; held_out=out_data; hold_out=hold_out+1; dst_wait=dst_wait+1;
                end else begin out_ready=1; results=results+1; hold_out=0; end
            end
            #1;
            if(dut.state==4 || dut.state==5 || dut.state==6) compute_cycles=compute_cycles+1;
            if(dut.drive && dut.lane_ready) lane_inputs=lane_inputs+1;
            if(dut.result_valid && dut.state==6) lane_results=lane_results+1;
            tick; cycle=cycle+1;
        end
        if(!done || lane_inputs!=640 || lane_results!=32 || a_beats!=86 || w_beats!=(PAIR?680:1360) ||
           results!=8 || requests!=(PAIR?6:10) || ram_loads!=(PAIR?360:680) || (mode!=0 && underfeeds!=requests))
            $fatal(1,"coverage/completion counts");
        repeat(10) begin if(req_valid || out_valid || in_ready) $fatal(1,"post-completion activity"); tick; end
        $display("PASS pair=%0d mode=%0d cycles=%0d requests=%0d bursts=%0d act_beats=%0d weight_beats=%0d output_beats=%0d lane_blocks=%0d lane_rows=%0d ram_loads=%0d req_stalls=%0d source_stalls=%0d sink_stalls=%0d tail_holes=%0d compute_cycles=%0d",
                 PAIR,mode,cycle,requests,bursts,a_beats,w_beats,results,lane_inputs,lane_results,ram_loads,req_wait,src_wait,dst_wait,underfeeds,compute_cycles);
        $finish;
    end
endmodule
