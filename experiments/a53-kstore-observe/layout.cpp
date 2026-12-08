#include <cstddef>
#include <cstdio>
#include "ggml.h"
int main(){
    using T=ggml_tensor;
    std::printf("%zu %zu %zu %zu %zu %zu %zu\n", sizeof(T),offsetof(T,ne),offsetof(T,nb),
        offsetof(T,op),offsetof(T,src),offsetof(T,data),offsetof(T,name));
}
