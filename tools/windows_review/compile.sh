set -eu
export PATH="$PWD/build-tools/cmake/data/bin:$PWD/build-tools/bin:$PWD/devroot/usr/bin:$PATH"
# Map compiler diagnostics to the original reference prefix for byte-identical builds.
export CFLAGS="-ffile-prefix-map=$PWD=/tmp/nx7"
export CXXFLAGS="$CFLAGS"
export SOURCE_DATE_EPOCH=1798671600
cmake -S llama.cpp-b13842 -B cpu -G Ninja -DCMAKE_SYSTEM_NAME=Windows -DCMAKE_SYSTEM_PROCESSOR=AMD64 \
 -DCMAKE_C_COMPILER=x86_64-w64-mingw32-gcc-posix -DCMAKE_CXX_COMPILER=x86_64-w64-mingw32-g++-posix \
 -DCMAKE_RC_COMPILER=x86_64-w64-mingw32-windres -DCMAKE_EXE_LINKER_FLAGS="-static -static-libgcc -static-libstdc++ -s -Wl,--no-insert-timestamp" \
 -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE='-O2 -DNDEBUG -Wa,-mbig-obj' -DCMAKE_C_FLAGS_RELEASE='-O3 -DNDEBUG' \
 -DBUILD_SHARED_LIBS=OFF -DGGML_STATIC=ON -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF -DGGML_CCACHE=OFF \
 -DGGML_SSE42=OFF -DGGML_AVX=OFF -DGGML_AVX2=OFF -DGGML_BMI2=OFF -DGGML_FMA=OFF -DGGML_F16C=OFF \
 -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_SERVER=OFF -DLLAMA_BUILD_UI=OFF \
 -DLLAMA_BUILD_APP=OFF -DLLAMA_CONNECT=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_SUBPROCESS=OFF \
 -DLLAMA_BUILD_TOOLS=ON -DGGML_RPC=OFF -DGGML_BACKEND_DL=OFF -DGGML_CPU_REPACK=OFF -DLLAMA_ALL_WARNINGS=OFF
cmake --build cpu --target llama-completion --parallel 4
file cpu/bin/llama-completion.exe
objdump -p cpu/bin/llama-completion.exe|grep 'DLL Name'
sha256sum cpu/bin/llama-completion.exe
cp cpu/bin/llama-completion.exe engine-win32/
cmake -S llama.cpp-b13842 -B cpu -DGGML_AVX2=ON -DGGML_AVX=ON -DGGML_SSE42=ON -DGGML_FMA=ON -DGGML_F16C=ON
cmake --build cpu --target llama-completion --parallel 4
cp cpu/bin/llama-completion.exe engine-win32/llama-avx2.exe
sha256sum engine-win32/*.exe
objdump -p engine-win32/llama-avx2.exe | grep 'DLL Name'
