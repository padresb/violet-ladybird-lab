/* Dynamic linkage fixture for an isolated VioletOS guest. */
#include <stdint.h>
static __thread uint32_t counter = 1;
uint32_t next_count(void) { return ++counter; }
