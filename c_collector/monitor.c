#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dirent.h>
#include <ctype.h>
#include <unistd.h>

#define MAX_PROCS 1024

typedef struct {
    int pid;
    int ppid;
    char name[256];
    char state;
    int threads;
    long rss_kb;
    long priority;
    long nice;
} ProcessInfo;

typedef struct {
    unsigned long long user, nice, system, idle, iowait, irq, softirq, steal;
    unsigned long long ctxt;
} CpuStats;

// Helper to escape quotes/backslashes in process names for valid JSON
void print_json_string(const char *str) {
    putchar('"');
    for (const char *p = str; *p; p++) {
        if (*p == '"' || *p == '\\') {
            putchar('\\');
            putchar(*p);
        } else if ((unsigned char)*p >= 32) {
            putchar(*p);
        }
    }
    putchar('"');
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
        fscanf(fp, "%lf", &up);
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

int read_process_info(int pid, ProcessInfo *p) {
    char path[256], line[512];
    p->pid = pid;
    p->ppid = 0;
    strcpy(p->name, "unknown");
    p->state = '?';
    p->threads = 1;
    p->rss_kb = 0;
    p->priority = 20;
    p->nice = 0;

    // 1. Read /proc/[pid]/status for Name, State, PPid, Threads, VmRSS
    snprintf(path, sizeof(path), "/proc/%d/status", pid);
    FILE *fp = fopen(path, "r");
    if (!fp) return 0; // Process exited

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

    // 2. Read /proc/[pid]/stat for Priority and Nice value
    snprintf(path, sizeof(path), "/proc/%d/stat", pid);
    fp = fopen(path, "r");
    if (fp) {
        if (fgets(line, sizeof(line), fp)) {
            // Process name in stat is enclosed in parentheses; find last ')'
            char *rparen = strrchr(line, ')');
            if (rparen && *(rparen + 1) == ' ') {
                char state_dummy;
                int ppid_dummy, pgrp, session, tty_nr, tpgid;
                unsigned int flags;
                unsigned long minflt, cminflt, majflt, cmajflt, utime, stime;
                long cutime, cstime, priority, nice;

                int matched = sscanf(rparen + 2,
                    "%c %d %d %d %d %d %u %lu %lu %lu %lu %lu %lu %ld %ld %ld %ld",
                    &state_dummy, &ppid_dummy, &pgrp, &session, &tty_nr, &tpgid,
                    &flags, &minflt, &cminflt, &majflt, &cmajflt,
                    &utime, &stime, &cutime, &cstime, &priority, &nice);
                if (matched >= 17) {
                    p->priority = priority;
                    p->nice = nice;
                }
            }
        }
        fclose(fp);
    }
    return 1;
}

int compare_procs_by_mem(const void *a, const void *b) {
    const ProcessInfo *pa = (const ProcessInfo *)a;
    const ProcessInfo *pb = (const ProcessInfo *)b;
    if (pb->rss_kb > pa->rss_kb) return 1;
    if (pb->rss_kb < pa->rss_kb) return -1;
    return 0;
}

int main() {
    CpuStats c1, c2;
    if (!read_cpu_stats(&c1)) {
        fprintf(stderr, "{\"error\": \"Failed to read /proc/stat\"}\n");
        return 1;
    }

    // Sleep 500ms to measure live CPU delta and context switch rate
    usleep(500000);
    read_cpu_stats(&c2);

    unsigned long long prev_idle = c1.idle + c1.iowait;
    unsigned long long curr_idle = c2.idle + c2.iowait;

    unsigned long long prev_non_idle = c1.user + c1.nice + c1.system + c1.irq + c1.softirq + c1.steal;
    unsigned long long curr_non_idle = c2.user + c2.nice + c2.system + c2.irq + c2.softirq + c2.steal;

    unsigned long long prev_total = prev_idle + prev_non_idle;
    unsigned long long curr_total = curr_idle + curr_non_idle;

    double total_diff = (double)(curr_total - prev_total);
    double idle_diff = (double)(curr_idle - prev_idle);
    double cpu_usage = (total_diff > 0) ? ((total_diff - idle_diff) / total_diff) * 100.0 : 0.0;

    // Context switches per second (since interval is 0.5s, multiply diff by 2)
    unsigned long long ctxt_rate = (c2.ctxt >= c1.ctxt) ? (c2.ctxt - c1.ctxt) * 2 : 0;

    long mem_total, mem_avail, swap_total, swap_free;
    read_memory_info(&mem_total, &mem_avail, &swap_total, &swap_free);
    double uptime = read_uptime();

    DIR *dir = opendir("/proc");
    if (!dir) {
        fprintf(stderr, "{\"error\": \"Failed to open /proc\"}\n");
        return 1;
    }

    ProcessInfo procs[MAX_PROCS];
    int count = 0;
    int running = 0, sleeping = 0, zombies = 0, stopped = 0;

    struct dirent *entry;
    while ((entry = readdir(dir)) != NULL) {
        if (is_numeric(entry->d_name)) {
            int pid = atoi(entry->d_name);
            ProcessInfo p;
            if (read_process_info(pid, &p)) {
                if (p.state == 'R') running++;
                else if (p.state == 'S' || p.state == 'I') sleeping++;
                else if (p.state == 'Z') zombies++;
                else if (p.state == 'T' || p.state == 't') stopped++;

                if (count < MAX_PROCS) {
                    procs[count++] = p;
                }
            }
        }
    }
    closedir(dir);

    // Sort processes by memory usage (RSS) descending
    qsort(procs, count, sizeof(ProcessInfo), compare_procs_by_mem);

    // Output JSON
    printf("{\n");
    printf("  \"uptime_seconds\": %.2f,\n", uptime);
    printf("  \"cpu\": {\n");
    printf("    \"usage_percent\": %.2f,\n", cpu_usage);
    printf("    \"context_switches_total\": %llu,\n", c2.ctxt);
    printf("    \"context_switches_per_sec\": %llu\n", ctxt_rate);
    printf("  },\n");
    printf("  \"memory\": {\n");
    printf("    \"total_kb\": %ld,\n", mem_total);
    printf("    \"available_kb\": %ld,\n", mem_avail);
    printf("    \"used_kb\": %ld,\n", mem_total - mem_avail);
    printf("    \"swap_total_kb\": %ld,\n", swap_total);
    printf("    \"swap_free_kb\": %ld,\n", swap_free);
    printf("    \"swap_used_kb\": %ld\n", swap_total - swap_free);
    printf("  },\n");
    printf("  \"process_summary\": {\n");
    printf("    \"total\": %d,\n", count);
    printf("    \"running\": %d,\n", running);
    printf("    \"sleeping\": %d,\n", sleeping);
    printf("    \"zombie\": %d,\n", zombies);
    printf("    \"stopped\": %d\n", stopped);
    printf("  },\n");
    printf("  \"processes\": [\n");

    for (int i = 0; i < count; i++) {
        printf("    {\"pid\": %d, \"ppid\": %d, \"name\": ", procs[i].pid, procs[i].ppid);
        print_json_string(procs[i].name);
        printf(", \"state\": \"%c\", \"threads\": %d, \"rss_kb\": %ld, \"priority\": %ld, \"nice\": %ld}%s\n",
               procs[i].state, procs[i].threads, procs[i].rss_kb, procs[i].priority, procs[i].nice,
               (i < count - 1) ? "," : "");
    }

    printf("  ]\n");
    printf("}\n");

    return 0;
}
