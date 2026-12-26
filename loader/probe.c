#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <spawn.h>
#include <string.h>
#include <sys/wait.h>

extern char **environ;
extern uint32_t next_count(void);
int main(int argc, char **argv) {
    int worker = argc > 1 && strcmp(argv[1], "child") == 0;
    void *lib = dlopen("libsample.so", RTLD_NOW);
    if (!lib) { fprintf(stderr, "ldcheck: dlopen: %s\n", dlerror()); return 2; }
    uint32_t (*read_counter)(void) = dlsym(lib, "next_count");
    if (!read_counter || next_count() != 2 || read_counter() != 3) return 3;
    if (worker) { puts("ldcheck: worker loaded library and TLS"); return 0; }
    puts("ldcheck: main loaded library and TLS");
    char *args[] = {"/apps/ldcheck/libexec/worker", "child", NULL};
    pid_t child;
    int status = -1;
    int e = posix_spawn(&child, args[0], NULL, NULL, args, environ);
    if (e) { fprintf(stderr, "ldcheck: posix_spawn: %s\n", strerror(e)); return 4; }
    if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status) != 0) {
        fprintf(stderr, "ldcheck: bad child status %d\n", status); return 5;
    }
    if (next_count() != 4) return 6;
    puts("ldcheck: main and worker passed");
    return 0;
}
