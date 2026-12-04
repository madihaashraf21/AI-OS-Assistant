#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dirent.h>
#include <ctype.h>
#include <unistd.h>
#include <time.h>
#include <signal.h>
#include <errno.h>
#include <sys/prctl.h>

#define MAX_PROCS 1024
#define PF_KTHREAD 0x00200000

typedef struct {
    int pid;
    int ppid;
    char name[256];
    char state;
    int threads;
    long rss_kb;
    long priority;
    long nice;
    unsigned int flags;
    int is_kthread;
    unsigned long long start_time;
    unsigned long long total_ticks;
    double cpu_percent;
} ProcessInfo;

typedef struct {
    int pid;
    unsigned long long start_time;
    unsigned long long total_ticks;
} ProcHistory;

typedef struct {
    unsigned long long user, nice, system, idle, iowait, irq, softirq, steal;
    unsigned long long ctxt;
} CpuStats;

static ProcHistory prev_procs[MAX_PROCS];
static int prev_proc_count = 0;

void handle_sigpipe(int sig) {
    (void)sig;
    _exit(0);
}

void print_json_string(const char *str) {
    putchar('"');
    for (const char *p = str; *p; p++) {
        unsigned char c = (unsigned char)*p;
        if (c == '"' || c == '\\') {
            putchar('\\');
            putchar(c);
        } else if (c == '\n') {
            fputs("\\n", stdout);
        } else if (c == '\r') {
            fputs("\\r", stdout);
        } else if (c == '\t') {
            fputs("\\t", stdout);
        } else if (c < 32) {
            printf("\\u%04x", c);
        } else {
            putchar(c);
        }
    }
    putchar('"');
}

double monotonic_now_sec() {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

long long wall_now_ms() {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return (long long)ts.tv_sec * 1000LL + (long long)(ts.tv_nsec / 1000000L);
}

int read_cpu_stats(CpuStats *stats) {
    FILE *fp = fopen("/proc/stat", "r");
    if (!fp) return 0;

    char line[512];
    int got_cpu = 0;
    stats->ctxt = 0;

    while (fgets(line, sizeof(line), fp)) {
        if (!got_cpu && strncmp(line, "cpu ", 4) == 0) {
            sscanf(line + 4, "%llu %llu %llu %llu %llu %llu %llu %llu",
                   &stats->user, &stats->nice, &stats->system, &stats->idle,
                   &stats->iowait, &stats->irq, &stats->softirq, &stats->steal);
            got_cpu = 1;
        } else if (strncmp(line, "ctxt ", 5) == 0) {
            sscanf(line + 5, "%llu", &stats->ctxt);
        }
    }
    fclose(fp);
    return got_cpu;
}

void read_memory_info(long *mem_total, long *mem_avail, long *swap_total, long *swap_free) {
    FILE *fp = fopen("/proc/meminfo", "r");
    *mem_total = *mem_avail = *swap_total = *swap_free = 0;
    if (!fp) return;

    char line[256];
    while (fgets(line, sizeof(line), fp)) {
        if (strncmp(line, "MemTotal:", 9) == 0) sscanf(line + 9, "%ld", mem_total);
        else if (strncmp(line, "MemAvailable:", 13) == 0) sscanf(line + 13, "%ld", mem_avail);
        else if (strncmp(line, "SwapTotal:", 10) == 0) sscanf(line + 10, "%ld", swap_total);
        else if (strncmp(line, "SwapFree:", 9) == 0) sscanf(line + 9, "%ld", swap_free);
    }
    fclose(fp);
}

double read_uptime() {
    FILE *fp = fopen("/proc/uptime", "r");
    double up = 0.0;
    if (fp) {
        if (fscanf(fp, "%lf", &up) != 1) up = 0.0;
        fclose(fp);
    }
    return up;
}

int is_numeric(const char *s) {
    while (*s) {
        if (!isdigit((unsigned char)*s)) return 0;
        s++;
    }
    return 1;
}

unsigned long long lookup_prev_ticks(int pid, unsigned long long start_time, int *found) {
    for (int i = 0; i < prev_proc_count; i++) {
        if (prev_procs[i].pid == pid && prev_procs[i].start_time == start_time) {
            *found = 1;
            return prev_procs[i].total_ticks;
        }
    }
    *found = 0;
    return 0;
}

int read_process_info(int pid, ProcessInfo *p) {
    char path[256], line[1024];
    p->pid = pid;
    p->ppid = 0;
    strcpy(p->name, "unknown");
    p->state = '?';
    p->threads = 1;
    p->rss_kb = 0;
    p->priority = 20;
    p->nice = 0;
    p->flags = 0;
    p->is_kthread = 0;
    p->start_time = 0;
    p->total_ticks = 0;
    p->cpu_percent = 0.0;

    snprintf(path, sizeof(path), "/proc/%d/status", pid);
    FILE *fp = fopen(path, "r");
    if (!fp) return 0; // ENOENT mid-read: skip cleanly

    while (fgets(line, sizeof(line), fp)) {
        if (strncmp(line, "Name:", 5) == 0) {
            char *val = line + 5;
            while (*val == ' ' || *val == '\t') val++;
            val[strcspn(val, "\r\n")] = 0;
            strncpy(p->name, val, sizeof(p->name) - 1);
            p->name[sizeof(p->name) - 1] = '\0';
        } else if (strncmp(line, "State:", 6) == 0) {
            char *val = line + 6;
            while (*val == ' ' || *val == '\t') val++;
            p->state = *val;
        } else if (strncmp(line, "PPid:", 5) == 0) {
            sscanf(line + 5, "%d", &p->ppid);
        } else if (strncmp(line, "Threads:", 8) == 0) {
            sscanf(line + 8, "%d", &p->threads);
        } else if (strncmp(line, "VmRSS:", 6) == 0) {
            sscanf(line + 6, "%ld", &p->rss_kb);
        }
    }
    fclose(fp);

    snprintf(path, sizeof(path), "/proc/%d/stat", pid);
    fp = fopen(path, "r");
    if (!fp) return 0; // Exited between status and stat read

    if (fgets(line, sizeof(line), fp)) {
        char *rparen = strrchr(line, ')');
        if (rparen && *(rparen + 1) == ' ') {
            char state_dummy;
            int ppid_dummy, pgrp, session, tty_nr, tpgid;
            unsigned int flags = 0;
            unsigned long minflt, cminflt, majflt, cmajflt, utime = 0, stime = 0;
            long cutime, cstime, priority, nice, num_threads, itrealvalue;
            unsigned long long starttime = 0;

            int matched = sscanf(rparen + 2,
                "%c %d %d %d %d %d %u %lu %lu %lu %lu %lu %lu %ld %ld %ld %ld %ld %ld %llu",
                &state_dummy, &ppid_dummy, &pgrp, &session, &tty_nr, &tpgid,
                &flags, &minflt, &cminflt, &majflt, &cmajflt,
                &utime, &stime, &cutime, &cstime, &priority, &nice,
                &num_threads, &itrealvalue, &starttime);
            if (matched >= 17) {
                p->flags = flags;
                p->is_kthread = (flags & PF_KTHREAD) ? 1 : 0;
                p->priority = priority;
                p->nice = nice;
                p->total_ticks = (unsigned long long)utime + (unsigned long long)stime;
            }
            if (matched >= 20) {
                p->start_time = starttime;
            }
        }
    }
    fclose(fp);
    return 1;
}

int compare_procs_by_mem(const void *a, const void *b) {
    const ProcessInfo *pa = (const ProcessInfo *)a;
    const ProcessInfo *pb = (const ProcessInfo *)b;
    if (pb->rss_kb > pa->rss_kb) return 1;
    if (pb->rss_kb < pa->rss_kb) return -1;
    return 0;
}

void emit_snapshot(const CpuStats *c1, const CpuStats *c2, double elapsed_sec, long clk_tck, int warming_up, int compact_line) {
    unsigned long long prev_idle = c1->idle + c1->iowait;
    unsigned long long curr_idle = c2->idle + c2->iowait;

    unsigned long long prev_non_idle = c1->user + c1->nice + c1->system + c1->irq + c1->softirq + c1->steal;
    unsigned long long curr_non_idle = c2->user + c2->nice + c2->system + c2->irq + c2->softirq + c2->steal;

    unsigned long long prev_total = prev_idle + prev_non_idle;
    unsigned long long curr_total = curr_idle + curr_non_idle;

    double total_diff = (curr_total >= prev_total) ? (double)(curr_total - prev_total) : 0.0;
    double idle_diff = (curr_idle >= prev_idle) ? (double)(curr_idle - prev_idle) : 0.0;
    double cpu_usage = (!warming_up && total_diff > 0.0) ? ((total_diff - idle_diff) / total_diff) * 100.0 : 0.0;

    unsigned long long ctxt_diff = (c2->ctxt >= c1->ctxt) ? (c2->ctxt - c1->ctxt) : 0;
    unsigned long long ctxt_rate = (!warming_up && elapsed_sec > 0.0) ? (unsigned long long)(ctxt_diff / elapsed_sec) : 0;

    long mem_total, mem_avail, swap_total, swap_free;
    read_memory_info(&mem_total, &mem_avail, &swap_total, &swap_free);
    double uptime = read_uptime();

    DIR *dir = opendir("/proc");
    if (!dir) {
        fprintf(stderr, "{\"error\": \"Failed to open /proc\"}\n");
        return;
    }

    ProcessInfo procs[MAX_PROCS];
    ProcHistory next_history[MAX_PROCS];
    int count = 0, running = 0, sleeping = 0, zombies = 0, stopped = 0;

    struct dirent *entry;
    while ((entry = readdir(dir)) != NULL) {
        if (is_numeric(entry->d_name)) {
            int pid = atoi(entry->d_name);
            ProcessInfo p;
            if (read_process_info(pid, &p)) {
                int found_prev = 0;
                unsigned long long prev_t = lookup_prev_ticks(p.pid, p.start_time, &found_prev);
                if (!warming_up && found_prev && elapsed_sec > 0.0 && clk_tck > 0 && p.total_ticks >= prev_t) {
                    double proc_sec = (double)(p.total_ticks - prev_t) / (double)clk_tck;
                    p.cpu_percent = (proc_sec / elapsed_sec) * 100.0;
                }

                if (p.state == 'R') running++;
                else if (p.state == 'S' || p.state == 'I') sleeping++;
                else if (p.state == 'Z') zombies++;
                else if (p.state == 'T' || p.state == 't') stopped++;

                if (count < MAX_PROCS) {
                    procs[count] = p;
                    next_history[count].pid = p.pid;
                    next_history[count].start_time = p.start_time;
                    next_history[count].total_ticks = p.total_ticks;
                    count++;
                }
            }
        }
    }
    closedir(dir);

    memcpy(prev_procs, next_history, sizeof(ProcHistory) * count);
    prev_proc_count = count;

    qsort(procs, count, sizeof(ProcessInfo), compare_procs_by_mem);

    const char *sep = compact_line ? " " : "\n";
    printf("{%s", sep);
    printf("  \"schema_version\": 2,%s", sep);
    printf("  \"warming_up\": %s,%s", warming_up ? "true" : "false", sep);
    printf("  \"timestamp_ms\": %lld,%s", wall_now_ms(), sep);
    printf("  \"uptime_seconds\": %.2f,%s", uptime, sep);
    printf("  \"cpu\": {\"usage_percent\": %.2f, \"context_switches_total\": %llu, \"context_switches_per_sec\": %llu},%s",
           cpu_usage, c2->ctxt, ctxt_rate, sep);
    printf("  \"memory\": {\"total_kb\": %ld, \"available_kb\": %ld, \"used_kb\": %ld, \"swap_total_kb\": %ld, \"swap_free_kb\": %ld, \"swap_used_kb\": %ld},%s",
           mem_total, mem_avail, mem_total - mem_avail, swap_total, swap_free, swap_total - swap_free, sep);
    printf("  \"process_summary\": {\"total\": %d, \"running\": %d, \"sleeping\": %d, \"zombie\": %d, \"stopped\": %d},%s",
           count, running, sleeping, zombies, stopped, sep);
    printf("  \"processes\": [");

    for (int i = 0; i < count; i++) {
        printf("{\"pid\": %d, \"ppid\": %d, \"name\": ", procs[i].pid, procs[i].ppid);
        print_json_string(procs[i].name);
        printf(", \"state\": \"%c\", \"threads\": %d, \"rss_kb\": %ld, \"cpu_percent\": %.2f, \"priority\": %ld, \"nice\": %ld, \"is_kthread\": %d, \"start_time\": %llu}%s",
               procs[i].state, procs[i].threads, procs[i].rss_kb, procs[i].cpu_percent,
               procs[i].priority, procs[i].nice, procs[i].is_kthread, procs[i].start_time,
               (i < count - 1) ? "," : "");
    }
    printf("]%s}\n", sep);
    fflush(stdout);
}

int main(int argc, char *argv[]) {
    setvbuf(stdout, NULL, _IOLBF, 0);
    signal(SIGPIPE, handle_sigpipe);
    prctl(PR_SET_PDEATHSIG, SIGTERM);

    long clk_tck = sysconf(_SC_CLK_TCK);
    if (clk_tck <= 0) clk_tck = 100;

    int stream_mode = 0;
    double interval_sec = 2.0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--stream") == 0) {
            stream_mode = 1;
        } else if (strcmp(argv[i], "--interval") == 0 && i + 1 < argc) {
            interval_sec = atof(argv[++i]);
            if (interval_sec < 0.2) interval_sec = 0.2;
        }
    }

    CpuStats c1, c2;
    if (!read_cpu_stats(&c1)) {
        fprintf(stderr, "{\"error\": \"Failed to read /proc/stat\"}\n");
        return 1;
    }

    if (!stream_mode) {
        double t1 = monotonic_now_sec();
        // Seed initial process ticks
        emit_snapshot(&c1, &c1, 0.0, clk_tck, 1, 0);
        // Wait briefly for real delta in single-shot mode
        usleep(300000);
        double t2 = monotonic_now_sec();
        read_cpu_stats(&c2);
        emit_snapshot(&c1, &c2, t2 - t1, clk_tck, 0, 0);
        return 0;
    }

    double t_prev = monotonic_now_sec();
    // Emit initial warm-up baseline frame so Python has immediate process metadata without fake CPU spikes
    emit_snapshot(&c1, &c1, 0.0, clk_tck, 1, 1);

    useconds_t sleep_us = (useconds_t)(interval_sec * 1000000.0);
    while (1) {
        usleep(sleep_us);
        double t_now = monotonic_now_sec();
        if (!read_cpu_stats(&c2)) break;
        emit_snapshot(&c1, &c2, t_now - t_prev, clk_tck, 0, 1);
        c1 = c2;
        t_prev = t_now;
    }
    return 0;
}
