#include "kv_gpio.h"

static void check_completion(struct bridge *bus, const char *name)
{
    unsigned int error;
    uint32_t status;
    uint64_t deadline = milliseconds() + 500;
    do {
        status = transfer(bus, 0, 0, 0, &error);
        if (error || status != 1)
            break;
    } while (milliseconds() < deadline);
    if (error || status != 2) {
        fprintf(stderr, "%s: completion status=%u error=%u\n", name, status, error);
        exit(EXIT_FAILURE);
    }
}

static int replay(FILE *vectors, struct bridge *bus)
{
    char line[160], name[64] = "setup", extra;
    unsigned int expected = 0, completed = 0, gemma = 0, pages = 0, line_number = 0;
    uint32_t result[5] = {0};
    while (fgets(line, sizeof(line), vectors)) {
        unsigned int op, address, want_error, stall, error;
        uint32_t value, actual;
        line_number++;
        if (sscanf(line, "%u", &op) == 1) {
            switch (op) {
            case 0:
                reset_bridge(bus);
                continue;
            case 1:
            case 2:
                if (sscanf(line, "%u %x %x %x %x %c", &op, &address, &value,
                           &want_error, &stall, &extra) != 5 || address > 0xff || want_error > 1)
                    break;
                actual = transfer(bus, op == 1, address, value, &error);
                if (op == 1)
                    value = 0;
                if (actual != value || error != want_error) {
                    fprintf(stderr, "%s line %u addr 0x%02x: actual=%08x/%u expected=%08x/%u\n",
                            name, line_number, address, actual, error, value, want_error);
                    return EXIT_FAILURE;
                }
                if (op == 2 && !error && address >= 0x0c && address <= 0x1c)
                    result[(address - 0x0c) / 4] = actual;
                if (op == 2 && !error && address == 0x20) {
                    printf("PASS %s pages=%u denom=%u sums=[%d,%d,%d,%d] tag=%u epoch=%u\n",
                           name, pages, result[0], (int32_t)result[1], (int32_t)result[2],
                           (int32_t)result[3], (int32_t)result[4], actual & 255, actual >> 8);
                    completed++;
                    if (strncmp(name, "gemma_", 6) == 0)
                        gemma++;
                }
                continue;
            case 3:
                check_completion(bus, name);
                continue;
            case 4:
                if (sscanf(line, "%u %63s %u %c", &op, name, &pages, &extra) != 3 ||
                    pages < 1 || pages > 4 || completed != expected)
                    break;
                expected++;
                continue;
            default:
                break;
            }
        }
        fprintf(stderr, "Malformed vector on line %u\n", line_number);
        return EXIT_FAILURE;
    }
    if (ferror(vectors) || gemma == 0 || completed != expected) {
        fputs("Incomplete or unreadable replay\n", stderr);
        return EXIT_FAILURE;
    }
    printf("PASS: KV260 hardware matched %u queries (%u Gemma) across %u transfers\n",
           completed, gemma, bus->transfers);
    return EXIT_SUCCESS;
}

int main(int argc, char **argv)
{
    if (argc != 4) {
        fprintf(stderr, "usage: %s cmd-gpiochip data-gpiochip vectors.txt\n", argv[0]);
        return EXIT_FAILURE;
    }
    FILE *vectors = fopen(argv[3], "r");
    if (!vectors)
        fail("open vectors");
    struct bridge bus = open_bridge(argv[1], argv[2]);
    int status = replay(vectors, &bus);
    close(bus.status);
    close(bus.rdata);
    close(bus.wdata);
    close(bus.control);
    fclose(vectors);
    return status;
}
