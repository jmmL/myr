/* Just what gonet_c.h, gonet_rows.h and gonet_vec.h use, for a freestanding WebAssembly build. */
#pragma once
#define INFINITY (__builtin_inff())
#define sqrt(x) __builtin_sqrt(x)
#define sqrtf(x) __builtin_sqrtf(x)
__attribute__((import_module("env"), import_name("expf"))) float expf(float);
__attribute__((import_module("env"), import_name("tanh"))) double tanh(double);
