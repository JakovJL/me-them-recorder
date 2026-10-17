cmake_minimum_required(VERSION 3.24)
project(MeThemLiveRuntime VERSION 1.0.0 LANGUAGES C CXX)

include(FetchContent)

option(ME_THEM_LIVE_VULKAN "Build the Vulkan backend in addition to CPU" ON)

# One audited upstream revision defines the ABI and model support of this
# runtime artifact. Updating it requires a new LIVE_RUNTIME_VERSION.
set(TRANSCRIBE_CPP_COMMIT "63a44d9239d610b3908e8a66b384924cd4a77217")
set(TRANSCRIBE_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(TRANSCRIBE_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(TRANSCRIBE_BUILD_TOOLS OFF CACHE BOOL "" FORCE)
set(TRANSCRIBE_BUILD_SHARED OFF CACHE BOOL "" FORCE)
set(TRANSCRIBE_USE_OPENMP OFF CACHE BOOL "" FORCE)
set(TRANSCRIBE_USE_SYSTEM_BLAS OFF CACHE BOOL "" FORCE)
set(TRANSCRIBE_X86_CONSERVATIVE ON CACHE BOOL "" FORCE)
# livefix4: TRANSCRIBE_X86_CONSERVATIVE alone yields a zero-SIMD binary
# (measured 2026-10-17: strict-CPU paired-stream RTF 1.2 vs 0.3 with SIMD).
# The conservative floor above only fills flags that are still undefined,
# so these explicit cache entries win and pin the shipped SIMD tier:
# AVX2+FMA+F16C+BMI2+SSE4.2, never -march=native, never AVX512. Runtime
# CPU dispatch is not available here (GGML_CPU_ALL_VARIANTS requires
# GGML_BACKEND_DL + shared libs, incompatible with this static wrapper),
# so the artifact requires an AVX2-capable CPU (roughly Haswell 2013+).
set(GGML_AVX ON CACHE BOOL "" FORCE)
set(GGML_AVX2 ON CACHE BOOL "" FORCE)
set(GGML_FMA ON CACHE BOOL "" FORCE)
set(GGML_F16C ON CACHE BOOL "" FORCE)
set(GGML_BMI2 ON CACHE BOOL "" FORCE)
set(GGML_SSE42 ON CACHE BOOL "" FORCE)
set(TRANSCRIBE_VULKAN ${ME_THEM_LIVE_VULKAN} CACHE BOOL "" FORCE)
set(TRANSCRIBE_CUDA OFF CACHE BOOL "" FORCE)
set(TRANSCRIBE_HIP OFF CACHE BOOL "" FORCE)
set(TRANSCRIBE_INSTALL OFF CACHE BOOL "" FORCE)

if(MSVC)
    # The downloaded runtime must not require a separately installed VC
    # redistributable. This setting propagates to FetchContent dependencies.
    set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
endif()

FetchContent_Declare(
    transcribe_cpp
    GIT_REPOSITORY https://github.com/handy-computer/transcribe.cpp.git
    GIT_TAG ${TRANSCRIBE_CPP_COMMIT}
    GIT_SHALLOW FALSE
    GIT_PROGRESS TRUE
)
FetchContent_MakeAvailable(transcribe_cpp)

# Upstream's transcribe target currently uses CMAKE_SOURCE_DIR for its public
# include directory. That is correct for a standalone checkout but points at
# this wrapper's live-runtime/include when embedded through FetchContent. Add
# the pinned checkout's real include directory explicitly so both the library
# and this executable can resolve transcribe.h.
target_include_directories(transcribe PUBLIC
    $<BUILD_INTERFACE:${transcribe_cpp_SOURCE_DIR}/include>
)

add_executable(MeThemLiveRuntime src/main.cpp)
target_compile_features(MeThemLiveRuntime PRIVATE cxx_std_17)
target_link_libraries(MeThemLiveRuntime PRIVATE transcribe)
if(MSVC)
    target_compile_options(MeThemLiveRuntime PRIVATE /W4 /utf-8)
    # Resolve the Vulkan loader on first backend use: a machine without any
    # vendor GPU driver must still start and fall back to the CPU backend
    # instead of failing process creation on a missing vulkan-1.dll.
    target_link_options(MeThemLiveRuntime PRIVATE "/DELAYLOAD:vulkan-1.dll")
    target_link_libraries(MeThemLiveRuntime PRIVATE delayimp)
else()
    target_compile_options(MeThemLiveRuntime PRIVATE -Wall -Wextra -Wpedantic)
endif()

install(TARGETS MeThemLiveRuntime RUNTIME DESTINATION .)
