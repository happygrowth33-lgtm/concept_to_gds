module kv_tb;
    reg clk=0;always #5 clk=~clk;
    reg resetn=0,clear=0,pair_active=1,context_one=0,commit=0,commit_one=0,req=0,wr=0,accept=0;
    reg [7:0] op=0,layer=0;reg [15:0] first_position=511;
    reg [31:0] kv_base=32'h30000010,addr=0;reg [127:0] wdata=0;
    wire commit_done,commit_fault,ready,valid,error,mem_valid,mem_write,rsp_ready;
    wire [127:0] rdata,mem_wdata;wire [31:0] mem_addr;
    reg mem_ready=1,rsp_valid=0,rsp_error=0;reg [127:0] rsp_data=0;
    gemma_pair_kv dut(.*);
    function [31:0] address(input integer h,l,b);
        integer local_row;
        begin
            local_row=(l%6==5)?511+h:(511+h)%512;
            address=kv_base+((l/6*35328+l%6*512+local_row)*1024)+16*b;
        end
    endfunction
    function [127:0] pattern(input integer h,l,b);pattern={32'hcafe0000,h,l,b};endfunction
    task check(input reg cond,input string msg); if(cond!==1'b1) $fatal(1,"%s",msg);endtask
    task stage(input integer h,l,b);
        begin
            @(negedge clk);op=10;layer=l;context_one=h;addr=address(h,l,b);wdata=pattern(h,l,b);wr=1;req=1;accept=0;#1;
            check(ready && !mem_valid,"private append leaked to DDR");
            @(negedge clk);req=0;accept=1;#1;check(valid && !error,"private append reply");
            @(negedge clk);accept=0;
        end
    endtask
    task read_row(input integer h,l,b,input reg old_public);
        begin
            @(negedge clk);op=11;layer=l;context_one=h;addr=address(h,l,b);wr=0;req=1;#1;
            if(old_public)begin
                check(mem_valid && mem_addr==addr,"untouched ring slot must read public data");
                @(negedge clk);req=0;rsp_valid=1;rsp_data=128'habcd;accept=1;#1;check(valid && rdata==128'habcd,"old public data");end
            else begin
                check(!mem_valid && ready,"shadow missing");@(negedge clk);req=0;accept=1;#1;
                check(valid && !error && rdata==pattern(h,l,b),"wrong private KV");end
            @(negedge clk);rsp_valid=0;accept=0;
        end
    endtask
    reg [127:0] committed_zero[0:1151], overwritten_old[0:63];
    task flush_rows(input integer h,input integer fail_at);
        integer count;reg [127:0] mem_wdata_delayed;
        begin
            @(negedge clk);commit=1;commit_one=h;count=0;
            while(!commit_done)begin
                @(negedge clk);#1;
                if(mem_valid)begin
                    check(mem_write && mem_addr==address(h,count/64,count%64),"publish address/order");
                    check(mem_wdata==pattern(h,count/64,count%64),"publish data");
                    mem_wdata_delayed=mem_wdata;mem_ready=0;@(negedge clk);#1;check(mem_valid && mem_addr==address(h,count/64,count%64),"held request");
                    mem_ready=1;@(negedge clk);#1;check(rsp_ready && !commit_done,"missing B fence");
                    rsp_valid=1;rsp_error=(count==fail_at);
                    if(!rsp_error && h==0) committed_zero[count]=mem_wdata_delayed;
                    if(!rsp_error && h==1 && count<64) overwritten_old[count]=mem_wdata_delayed;
                    count=count+1;
                    @(negedge clk);rsp_valid=0;rsp_error=0;
                end
            end
            check(commit_fault==(fail_at>=0),"commit status");check(count==(fail_at>=0?fail_at+1:1152),"committed beats");
            commit=0;@(negedge clk);
        end
    endtask
    initial begin
        repeat(2)@(negedge clk);resetn=1;
        for(integer l=0;l<18;l++)begin
            for(integer b=0;b<64;b++)stage(0,l,b);
            read_row(0,l,3,0);read_row(1,l,22,1);
            for(integer b=0;b<64;b++)stage(1,l,b);
            read_row(1,l,43,0);
        end
        flush_rows(0,-1);flush_rows(1,501);
        for(integer n=0;n<1152;n++) check(committed_zero[n]==pattern(0,n/64,n%64),"published 511 row altered");
        for(integer n=0;n<64;n++) check(overwritten_old[n]==pattern(1,0,n),"old slot zero now partially published: same-session reads must be poisoned");
        @(negedge clk);clear=1;@(negedge clk);clear=0;commit=1;commit_one=1;
        @(negedge clk);#1;check(commit_done && commit_fault && !mem_valid,"incomplete shadow copy");
        $display("PASS 2304 shadow beats; sliding 511/512, global, prior read; 1152 position-0 public B fences; position-1 B error at beat 502; clear/incomplete refusal");$finish;
    end
    initial begin #1500000;$fatal(1,"timeout");end
endmodule
