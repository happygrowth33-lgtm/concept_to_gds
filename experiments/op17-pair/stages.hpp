// Compare row identities, strict per-shard order, A53 activation bytes and binary32 words.
struct Stages {
    unsigned row[3][4]{}, hidden_count=0, product_count=0, first[3]{}, last[3]{}, first_hidden=0,last_hidden=0;
    Buffer gold[3], hidden, product;
    void load(const std::string& dir, int slot) {
        std::string n=std::to_string(slot);
        gold[0]=file(dir+"/gate"+n,8192); gold[1]=file(dir+"/up"+n,8192); gold[2]=file(dir+"/down"+n,2560);
        hidden=file(dir+"/hidden"+n,2176); product=file(dir+"/product"+n,8192);
    }
    void observe(D& d, unsigned head, unsigned t) {
        unsigned phase=d.phase_out[head];
        for(unsigned p=0;p<4;p++) if((d.score_valid[head]>>p)&1) {
            ck(phase<3,"trace phase"); unsigned count=phase==2 ? 160 : 512;
            unsigned id=d.row_id[head][p],word=d.row_value[head][p];
            ck(id==p*count+row[phase][p] && row[phase][p]<count,"duplicate/missing/out of order row");
            ck(!std::memcmp(&word,&gold[phase][4*id],4),"A53 projection trace mismatch");
            ++row[phase][p]; if(!first[phase]) first[phase]=t;last[phase]=t;
        }
        if(d.product_valid[head]) {
            unsigned i=product_count++, id=(i/32%4)*512+(i/128)*32+i%32;
            ck(i<2048 && !std::memcmp(&d.product[head],&product[4*id],4),"GEGLU F32 product mismatch");
        }
        if(d.hidden_valid[head]) {
            ck(d.hidden_index[head]==hidden_count && hidden_count<64,"hidden block order");
            ck(!std::memcmp(&d.hidden[head][0],&hidden[34*hidden_count],34),"A53 GEGLU Q8 block mismatch");
            if(!hidden_count)first_hidden=t;last_hidden=t;hidden_count++;
        }
    }
    void finish() const {
        for(unsigned s=0;s<3;s++) for(auto n:row[s]) ck(n==(s==2?160u:512u),"partial stage");
        ck(hidden_count==64 && product_count==2048,"incomplete GEGLU");
    }
};
