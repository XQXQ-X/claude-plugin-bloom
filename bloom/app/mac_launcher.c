/* Bloom.app: starts ~/Bloom/app/mac/start.sh and waits for it. As its parent, this is the program macOS gives the
   permissions to, so it stays the same when Bloom itself changes. */
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static volatile pid_t child = 0;

static void pass_on(int number) {
    if (child > 0) kill(child, number);
}

int main(void) {
    char path[2048];
    const char *home = getenv("HOME");
    int status = 0;
    pid_t started = 0;
    if (!home || snprintf(path, sizeof path, "%s/Bloom/app/mac/start.sh", home) >= (int)sizeof path) return 1;
    char *args[] = {"/bin/sh", path, NULL};
    if (posix_spawn(&started, "/bin/sh", NULL, NULL, args, environ) != 0) return 1;
    child = started;
    signal(SIGTERM, pass_on);
    signal(SIGINT, pass_on);
    signal(SIGHUP, pass_on);
    while (waitpid(started, &status, 0) < 0) { }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
