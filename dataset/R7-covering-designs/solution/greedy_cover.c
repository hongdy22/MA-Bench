/* Oracle for R7: a textbook randomised greedy covering, then removal of redundant blocks.
 *
 *   greedy_cover V K T SEED OUT
 *
 * Each new block starts from a random uncovered T-subset and is extended one point at a
 * time, always by the point that covers the most still-uncovered T-subsets (ties broken at
 * random). When every T-subset is covered, blocks whose T-subsets are all covered at least
 * twice are deleted one by one. Deterministic for a given SEED. Nothing published is used;
 * this is the classical construction every covering-design paper starts from.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static int v, k, t;
static long long C[40][40];
static unsigned short *mult;        /* coverage multiplicity of every T-subset (colex rank) */
static long ntot, unc;
static uint64_t rs = 88172645463325252ULL;

static uint64_t rnd(void) { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return rs; }

static long rank_mask(uint32_t m) {
    long r = 0; int i = 0;
    while (m) { int c = __builtin_ctz(m); r += C[c][i + 1]; i++; m &= m - 1; }
    return r;
}

static uint32_t unrank(long r) {
    uint32_t m = 0;
    for (int i = t; i >= 1; i--) {
        int c = i - 1;
        while (C[c + 1][i] <= r) c++;
        m |= 1u << c; r -= C[c][i];
    }
    return m;
}

/* Visit every r-subset of the points of S (as a bit mask), OR-ed with `base`. */
typedef void (*visit_fn)(uint32_t, void *);
static void subsets(uint32_t S, int r, uint32_t base, visit_fn f, void *arg) {
    int pts[32], n = 0, idx[32];
    for (uint32_t m = S; m; m &= m - 1) pts[n++] = __builtin_ctz(m);
    if (n < r) return;
    for (int i = 0; i < r; i++) idx[i] = i;
    for (;;) {
        uint32_t m = base;
        for (int i = 0; i < r; i++) m |= 1u << pts[idx[i]];
        f(m, arg);
        int i = r - 1;
        while (i >= 0 && idx[i] == n - r + i) i--;
        if (i < 0) break;
        idx[i]++;
        for (int j = i + 1; j < r; j++) idx[j] = idx[j - 1] + 1;
    }
}

static void count_new(uint32_t m, void *arg) { if (!mult[rank_mask(m)]) ++*(int *)arg; }
static void add_cov(uint32_t m, void *arg) { (void)arg; long r = rank_mask(m); if (!mult[r]++) unc--; }
static void del_cov(uint32_t m, void *arg) { (void)arg; mult[rank_mask(m)]--; }
static void min_mult(uint32_t m, void *arg) {
    int x = mult[rank_mask(m)];
    if (x < *(int *)arg) *(int *)arg = x;
}

int main(int argc, char **argv) {
    if (argc != 6) { fprintf(stderr, "usage: greedy_cover V K T SEED OUT\n"); return 2; }
    v = atoi(argv[1]); k = atoi(argv[2]); t = atoi(argv[3]);
    long seed = atol(argv[4]);
    if (v < 2 || v > 31 || k < 1 || k > v || t < 1 || t > k) { fprintf(stderr, "bad parameters\n"); return 2; }
    rs ^= (uint64_t)(seed + 1) * 0x9E3779B97F4A7C15ULL;
    for (int i = 0; i < 16; i++) rnd();
    for (int n = 0; n < 40; n++) {
        C[n][0] = 1;
        for (int j = 1; j < 40; j++) C[n][j] = n ? C[n - 1][j - 1] + C[n - 1][j] : 0;
    }
    ntot = C[v][t]; unc = ntot;
    mult = calloc(ntot, sizeof *mult);
    int cap = 1024, nb = 0;
    uint32_t *blocks = malloc(cap * sizeof *blocks);
    if (!mult || !blocks) { fprintf(stderr, "out of memory\n"); return 1; }

    while (unc) {
        long r;
        do r = (long)(rnd() % (uint64_t)ntot); while (mult[r]);
        uint32_t S = unrank(r);
        for (int sz = t; sz < k; sz++) {
            int best = -1, bp = -1, nties = 0;
            for (int p = 0; p < v; p++) {
                if (S >> p & 1) continue;
                int g = 0;
                subsets(S, t - 1, 1u << p, count_new, &g);
                if (g > best) { best = g; bp = p; nties = 1; }
                else if (g == best && rnd() % (uint64_t)(++nties) == 0) bp = p;
            }
            S |= 1u << bp;
        }
        if (nb == cap) { cap *= 2; blocks = realloc(blocks, cap * sizeof *blocks); }
        blocks[nb++] = S;
        subsets(S, t, 0, add_cov, NULL);
    }

    /* Remove redundant blocks, in random order, until none is redundant. */
    for (int changed = 1; changed;) {
        changed = 0;
        for (int i = nb - 1; i > 0; i--) {             /* shuffle */
            int j = (int)(rnd() % (uint64_t)(i + 1));
            uint32_t tmp = blocks[i]; blocks[i] = blocks[j]; blocks[j] = tmp;
        }
        for (int i = 0; i < nb; i++) {
            int mm = 1 << 30;
            subsets(blocks[i], t, 0, min_mult, &mm);
            if (mm >= 2) {
                subsets(blocks[i], t, 0, del_cov, NULL);
                blocks[i--] = blocks[--nb];
                changed = 1;
            }
        }
    }

    FILE *out = fopen(argv[5], "w");
    if (!out) { perror(argv[5]); return 1; }
    for (int i = 0; i < nb; i++) {
        int first = 1;
        for (int p = 0; p < v; p++)
            if (blocks[i] >> p & 1) { fprintf(out, first ? "%d" : " %d", p + 1); first = 0; }
        fputc('\n', out);
    }
    fclose(out);
    printf("%d\n", nb);
    return 0;
}
