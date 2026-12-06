#pragma once

#include <errno.h>
#include <fcntl.h>
#include <linux/gpio.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

static void fail(const char *action)
{
    perror(action);
    exit(EXIT_FAILURE);
}

static int request_lines(int chip, unsigned int first, unsigned int count,
                         unsigned int flags, unsigned int initial)
{
    struct gpiohandle_request request = {
        .flags = flags,
        .lines = count,
        .consumer_label = "kv260-npu-replay"
    };
    for (unsigned int i = 0; i < count; i++) {
        request.lineoffsets[i] = first + i;
        request.default_values[i] = (initial >> i) & 1;
    }
    if (ioctl(chip, GPIO_GET_LINEHANDLE_IOCTL, &request) < 0)
        fail("request GPIO lines");
    return request.fd;
}

#include <stdint.h>
#include <time.h>

struct bridge {
    int control, wdata, rdata, status;
    unsigned int toggle, transfers;
};

static int open_chip(const char *path, unsigned int width)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        fail(path);
    struct gpiochip_info info;
    if (ioctl(fd, GPIO_GET_CHIPINFO_IOCTL, &info) < 0)
        fail("read GPIO chip info");
    if (info.lines != width) {
        fprintf(stderr, "%s: expected %u lines, got %u\n", path, width, info.lines);
        exit(EXIT_FAILURE);
    }
    return fd;
}

static void set_lines(int fd, unsigned int width, uint32_t value)
{
    struct gpiohandle_data data = {0};
    for (unsigned int i = 0; i < width; i++)
        data.values[i] = (value >> i) & 1;
    if (ioctl(fd, GPIOHANDLE_SET_LINE_VALUES_IOCTL, &data) < 0)
        fail("write GPIO");
}

static uint32_t get_lines(int fd, unsigned int width)
{
    struct gpiohandle_data data;
    if (ioctl(fd, GPIOHANDLE_GET_LINE_VALUES_IOCTL, &data) < 0)
        fail("read GPIO");
    uint32_t value = 0;
    for (unsigned int i = 0; i < width; i++)
        value |= (uint32_t)data.values[i] << i;
    return value;
}

static uint64_t milliseconds(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
        fail("read monotonic clock");
    return (uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static unsigned int wait_ack(struct bridge *bus)
{
    uint64_t deadline = milliseconds() + 500;
    do {
        unsigned int status = get_lines(bus->status, 2);
        if ((status & 1) == bus->toggle)
            return status >> 1;
    } while (milliseconds() < deadline);
    fprintf(stderr, "GPIO acknowledgment timed out after %u transfers\n", bus->transfers);
    exit(EXIT_FAILURE);
}

static uint32_t transfer(struct bridge *bus, int write, unsigned int address,
                         uint32_t data, unsigned int *error)
{
    uint32_t control = address | ((uint32_t)write << 8);
    if (write) {
        set_lines(bus->wdata, 32, data);
        (void)get_lines(bus->status, 2);  /* Flush the write on this AXI slave. */
    }
    set_lines(bus->control, 11, control | (bus->toggle << 9));
    (void)get_lines(bus->rdata, 32);  /* Stage address and direction before commit. */
    bus->toggle ^= 1;
    set_lines(bus->control, 11, control | (bus->toggle << 9));
    *error = wait_ack(bus);
    bus->transfers++;
    return get_lines(bus->rdata, 32);
}

static void reset_bridge(struct bridge *bus)
{
    unsigned int hold = bus->toggle << 9;
    set_lines(bus->control, 11, hold | 0x400);
    (void)get_lines(bus->rdata, 32);
    if (wait_ack(bus) || get_lines(bus->rdata, 32)) {
        fputs("Reset did not clear the bridge response\n", stderr);
        exit(EXIT_FAILURE);
    }
    set_lines(bus->control, 11, hold);
}

static struct bridge open_bridge(const char *cmd_path, const char *data_path)
{
    int cmd = open_chip(cmd_path, 43);
    int data = open_chip(data_path, 34);
    struct bridge bus = {
        .control = request_lines(cmd, 0, 11, GPIOHANDLE_REQUEST_OUTPUT, 0x400),
        .wdata = request_lines(data, 0, 32, GPIOHANDLE_REQUEST_OUTPUT, 0),
        .rdata = request_lines(cmd, 11, 32, GPIOHANDLE_REQUEST_INPUT, 0),
        .status = request_lines(data, 32, 2, GPIOHANDLE_REQUEST_INPUT, 0)
    };
    close(cmd);
    close(data);
    return bus;
}
