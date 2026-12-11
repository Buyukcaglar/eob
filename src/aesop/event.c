/* SPDX-License-Identifier: GPL-3.0-or-later */
/* AESOP events (docs/99-phase5.md §4.3): the 128-entry circular queue, the 768 notification requests chained per
   event type, the dispatcher and the interrupt-time input sources (timer, keyboard, mouse) as the host delivers
   them at sync points. */
#include "aesop.h"

#include <stdio.h>
#include <string.h>

#define EV_QSIZE 128
#define NR_LSIZE 768
#define NSX_IN_REGION  0x100
#define NSX_OUT_REGION 0x200
#define NSX_TYPE       0x00FF
#define FIRST_INPUT_EVENT 2
#define LAST_INPUT_EVENT 17
#define LAST_SYS_EVENT 31
#define FIRST_APP_EVENT 32

typedef struct { int32_t next, prev, client; uint32_t message; int32_t parameter, status; } NREQ;
typedef struct { int32_t type, owner, parameter; } EVENT;

static NREQ nr[NR_LSIZE];
static int32_t nr_first[NUM_EVTYPES];
static int32_t current_event_type;
static EVENT q[EV_QSIZE];
static uint32_t q_head, q_tail;

int32_t point_x, point_y;
int wait_ptr_state;                            /* INTRFACE: the timer's heartbeat stops while the wait pointer shows */
uint32_t heartbeat;
static int btn_left, btn_right, last_left, last_right;
int (*window_rect)(uint32_t wnd, int32_t *x1, int32_t *y1, int32_t *x2, int32_t *y2);

static int match(int32_t type, int32_t ev_par, int32_t test)
{
    if (type == SYS_FREE)
        return 0;
    if (test == -1)
        return 1;
    return type == SYS_TIMER ? ev_par >= test : ev_par == test;
}

void events_init(void)
{
    int i;
    for (i = 0; i < NUM_EVTYPES; i++)
        nr_first[i] = -1;
    nr_first[SYS_FREE] = 0;
    for (i = 0; i < NR_LSIZE; i++) {
        nr[i].next = i + 1;
        nr[i].prev = i - 1;
    }
    nr[NR_LSIZE - 1].next = -1;
    q_head = q_tail = 0;
}

static void free_append(int32_t cur)
{
    int32_t f = nr_first[SYS_FREE], last = -1;
    nr[cur].next = -1;
    if (f == -1) {
        nr_first[SYS_FREE] = cur;
        nr[cur].prev = -1;
        return;
    }
    while (f != -1)
        f = nr[last = f].next;
    nr[last].next = cur;
    nr[cur].prev = last;
}

static void unlink_req(int32_t event, int32_t cur, int32_t nxt, int32_t prev)
{
    nr[cur].client = -1;
    nr[cur].status = (nr[cur].status & ~NSX_TYPE) | SYS_FREE;
    if (nxt != -1)
        nr[nxt].prev = prev;
    if (prev != -1)
        nr[prev].next = nxt;
    else
        nr_first[event] = nxt;
    free_append(cur);
}

static void add_request(int32_t client, uint32_t message, int32_t event, int32_t parameter)
{
    int32_t i = nr_first[SYS_FREE], n, last = -1;
    if (i == -1)
        aesop_fatal("no notification slots left");
    nr_first[SYS_FREE] = nr[i].next;
    nr[i].next = -1;
    nr[i].client = client;
    nr[i].message = message;
    nr[i].parameter = parameter;
    nr[i].status = event;
    n = nr_first[event];
    if (n == -1) {
        nr_first[event] = i;
        nr[i].prev = -1;
    } else {
        while (n != -1)
            n = nr[last = n].next;
        nr[last].next = i;
        nr[i].prev = last;
    }
}

static void delete_requests(int32_t client, uint32_t message, int32_t event, int32_t parameter)
{
    int all = event == -1;
    if (all)
        event = 1;
    do {
        int32_t n = nr_first[event];
        while (n != -1) {
            int32_t cur = n, prev = nr[cur].prev;
            n = nr[cur].next;
            if (nr[cur].client != client)
                continue;
            if (message != 0xFFFFFFFFu && message != nr[cur].message)
                continue;
            if (!match(event, nr[cur].parameter, parameter))
                continue;
            unlink_req(event, cur, n, prev);
        }
    } while (all && ++event < NUM_EVTYPES);
}

void ev_cancel_entity(int32_t client)
{
    int32_t event;
    for (event = 1; event < NUM_EVTYPES; event++) {
        int32_t n = nr_first[event];
        while (n != -1) {
            int32_t cur = n, prev = nr[cur].prev;
            n = nr[cur].next;
            if (client == -1) {
                if (nr[cur].client >= NUM_ENTITIES || nr[cur].client == -1)
                    continue;
            } else if (nr[cur].client != client)
                continue;
            unlink_req(event, cur, n, prev);
        }
    }
}

int ev_find(int32_t type, int32_t parameter)
{
    uint32_t t = q_tail;
    while (t != q_head) {
        uint32_t s = t;
        t = (t + 1) % EV_QSIZE;
        if (q[s].type != type || !match(q[s].type, q[s].parameter, parameter))
            continue;
        return (int)s;
    }
    return -1;
}

void ev_set_parameter(int slot, int32_t parameter) { q[slot].parameter = parameter; }

static void ev_remove(int32_t type, int32_t parameter, int32_t owner)
{
    int t;
    for (t = 0; t < EV_QSIZE; t++) {
        if (owner != -1 && q[t].owner != owner)
            continue;
        if (type != -1 && q[t].type != type)
            continue;
        if (!match(q[t].type, q[t].parameter, parameter))
            continue;
        q[t].type = SYS_FREE;
    }
}

/* the parameters of the notification requests of an event type (-1: any), at most max of them; their number */
int ev_requests(int32_t type, int32_t *out, int max)
{
    int n = 0;
    int32_t i;
    if (type < 0 || type >= NUM_EVTYPES)
        return 0;
    for (i = nr_first[type]; i != -1; i = nr[i].next) {
        if (n < max)
            out[n] = nr[i].parameter;
        n++;
    }
    return n;
}

void ev_add(int32_t type, int32_t parameter, int32_t owner)
{
    q[q_head].type = type;
    q[q_head].owner = owner;
    q[q_head].parameter = parameter;
    q_head = (q_head + 1) % EV_QSIZE;
    if (q_head == q_tail)
        q_tail = (q_tail + 1) % EV_QSIZE;
}

static int scan_app_events(void)
{
    uint32_t t = q_tail;
    for (; t != q_head; t = (t + 1) % EV_QSIZE)
        if (q[t].type >= FIRST_APP_EVENT && q[t].type <= NUM_EVTYPES - 1)
            return 1;
    return 0;
}

/* ---- natives ---------------------------------------------------------------------------------------------- */
static uint32_t n_notify(int32_t argc, const uint32_t *a)
{
    (void)argc;
    add_request((int32_t)a[0], a[1], (int32_t)a[2], (int32_t)a[3]);
    return 0;
}

static uint32_t n_cancel(int32_t argc, const uint32_t *a)
{
    (void)argc;
    delete_requests((int32_t)a[0], a[1], (int32_t)a[2], (int32_t)a[3]);
    return 0;
}

static uint32_t n_peek_event(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    return q_tail != q_head;
}

static uint32_t n_dispatch_event(int32_t argc, const uint32_t *a)
{
    int32_t typ, par, own, n;
    (void)argc; (void)a;
    if (q_tail == q_head)
        return 0;
    typ = q[q_tail].type;
    par = q[q_tail].parameter;
    own = q[q_tail].owner;
    q_tail = (q_tail + 1) % EV_QSIZE;
    if (typ == SYS_FREE)
        return 0;
    if (typ >= 0 && typ <= LAST_SYS_EVENT && scan_app_events()) {
        ev_add(typ, par, own);                 /* system events wait behind application events */
        return 0;
    }
    current_event_type = typ;
    n = nr_first[typ];
    while (n != -1) {
        NREQ *r = &nr[n];
        n = r->next;
        if ((r->status & NSX_TYPE) != typ || r->client == -1 || typ != current_event_type)
            break;
        if (match(typ, par, r->parameter)) {
            uint8_t desc[8];
            desc[0] = (uint8_t)par; desc[1] = (uint8_t)(par >> 8);
            desc[2] = (uint8_t)(par >> 16); desc[3] = (uint8_t)(par >> 24);
            desc[4] = (uint8_t)own; desc[5] = (uint8_t)(own >> 8);
            desc[6] = (uint8_t)(own >> 16); desc[7] = (uint8_t)(own >> 24);
            rt_arguments(desc, 8);
            rt_execute((uint32_t)r->client, r->message, 0xFFFFFFFFu);
        }
    }
    return 0;
}

static uint32_t n_drain_event_queue(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    while (q_tail != q_head)
        n_dispatch_event(0, NULL);
    return 0;
}

static uint32_t n_post_event(int32_t argc, const uint32_t *a)
{
    (void)argc;
    ev_add((int32_t)a[1], (int32_t)a[2], (int32_t)a[0]);
    return 0;
}

static uint32_t n_send_event(int32_t argc, const uint32_t *a)
{
    (void)argc;
    ev_add((int32_t)a[1], (int32_t)a[2], (int32_t)a[0]);
    return n_drain_event_queue(0, NULL);
}

static uint32_t n_flush_event_queue(int32_t argc, const uint32_t *a)
{
    (void)argc;
    ev_remove((int32_t)a[1], (int32_t)a[2], (int32_t)a[0]);
    return 0;
}

static uint32_t n_flush_input_events(int32_t argc, const uint32_t *a)
{
    int i;
    (void)argc; (void)a;
    for (i = FIRST_INPUT_EVENT; i <= LAST_INPUT_EVENT; i++)
        ev_remove(i, -1, -1);
    if (current_event_type >= FIRST_INPUT_EVENT && current_event_type <= LAST_INPUT_EVENT)
        current_event_type = SYS_FREE;
    return 0;
}

static uint32_t n_getkey(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    for (;;) {                                 /* each poll is a sync point: input arrives while it waits */
        if (!aesop_sync)
            aesop_fatal("getkey without an input source");
        aesop_poll++;
        aesop_sync();
        if (ev_find(SYS_KEYDOWN, -1) >= 0)
            break;
    }
    ev_remove(SYS_KEYDOWN, -1, -1);
    return 0;
}

static uint32_t n_mouse_XY(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    return ((uint32_t)point_y << 16) + (uint32_t)point_x;
}

int mouse_in_window(uint32_t wnd)
{
    int32_t x1, y1, x2, y2;
    if (!window_rect || !window_rect(wnd, &x1, &y1, &x2, &y2))
        return 0;
    return point_x >= x1 && point_x <= x2 && point_y >= y1 && point_y <= y2;
}

static uint32_t n_mouse_in_window(int32_t argc, const uint32_t *a)
{
    (void)argc;
    return (uint32_t)mouse_in_window(a[0]);
}

static void events_reset(void)
{
    events_init();
    memset(q, 0, sizeof q);
    current_event_type = 0;
    point_x = point_y = 0;
    heartbeat = 0;
    btn_left = btn_right = last_left = last_right = 0;
    wait_ptr_state = 0;
}

void events_register(void)
{
    aesop_on_reset(events_reset);
    native_register("notify", n_notify);
    native_register("cancel", n_cancel);
    native_register("drain_event_queue", n_drain_event_queue);
    native_register("post_event", n_post_event);
    native_register("send_event", n_send_event);
    native_register("peek_event", n_peek_event);
    native_register("dispatch_event", n_dispatch_event);
    native_register("flush_event_queue", n_flush_event_queue);
    native_register("flush_input_events", n_flush_input_events);
    native_register("getkey", n_getkey);
    native_register("mouse_XY", n_mouse_XY);
    native_register("mouse_in_window", n_mouse_in_window);
}


void input_timer(void)
{
    if (wait_ptr_state <= 0) {
        ++heartbeat;
        if (!(heartbeat & 1)) {
            int s = ev_find(SYS_TIMER, -1);
            if (s < 0)
                ev_add(SYS_TIMER, (int32_t)(heartbeat >> 1), -1);
            else
                q[s].parameter = (int32_t)(heartbeat >> 1);
        }
    }
}

void input_key(uint32_t key)
{
    uint32_t ascii = key & 0xFF;
    if (key == 0x4CF0 || ascii == 0 || ascii == 0xE0)   /* KP_5 and extended keys keep their scan code */
        ev_add(SYS_KEYDOWN, (int32_t)key, -1);
    else
        ev_add(SYS_KEYDOWN, (int32_t)ascii, -1);
}

void input_mouse_move(int32_t px, int32_t py)
{
    int32_t n;
    int s;
    point_x = px;
    point_y = py;
    s = ev_find(SYS_MOUSEMOVE, -1);
    if (s < 0)
        ev_add(SYS_MOUSEMOVE, (int32_t)(((uint32_t)py << 16) | (uint32_t)px), -1);
    else
        q[s].parameter = (int32_t)(((uint32_t)py << 16) | (uint32_t)px);
    for (n = nr_first[SYS_ENTER_REGION]; n != -1;) {
        NREQ *r = &nr[n];
        n = r->next;
        if (mouse_in_window((uint32_t)r->parameter)) {
            if (r->status & NSX_IN_REGION)
                continue;
            r->status |= NSX_IN_REGION;
            ev_add(SYS_ENTER_REGION, r->parameter, -1);
        } else
            r->status &= ~NSX_IN_REGION;
    }
    for (n = nr_first[SYS_LEAVE_REGION]; n != -1;) {
        NREQ *r = &nr[n];
        n = r->next;
        if (!mouse_in_window((uint32_t)r->parameter)) {
            if (!(r->status & NSX_OUT_REGION))
                continue;
            r->status &= ~NSX_OUT_REGION;
            ev_add(SYS_LEAVE_REGION, r->parameter, -1);
        } else
            r->status |= NSX_OUT_REGION;
    }
}

static void region_events(int32_t type)
{
    int32_t n = nr_first[type];
    while (n != -1) {
        NREQ *r = &nr[n];
        n = r->next;
        if (mouse_in_window((uint32_t)r->parameter))
            ev_add(type, r->parameter, -1);
    }
}

void input_mouse_buttons(int left, int right)
{
    btn_left = left;
    btn_right = right;
    if (btn_left != last_left) {
        ev_add(btn_left ? SYS_CLICK : SYS_RELEASE, 0, -1);
        ev_add(btn_left ? SYS_LEFT_CLICK : SYS_LEFT_RELEASE, 0, -1);
        region_events(btn_left ? SYS_LEFT_CLICK_REGION : SYS_LEFT_RELEASE_REGION);
        region_events(btn_left ? SYS_CLICK_REGION : SYS_RELEASE_REGION);
        last_left = btn_left;
    }
    if (btn_right != last_right) {
        ev_add(btn_right ? SYS_CLICK : SYS_RELEASE, 0, -1);
        ev_add(btn_right ? SYS_RIGHT_CLICK : SYS_RIGHT_RELEASE, 0, -1);
        region_events(btn_right ? SYS_RIGHT_CLICK_REGION : SYS_RIGHT_RELEASE_REGION);
        region_events(btn_right ? SYS_CLICK_REGION : SYS_RELEASE_REGION);
        last_right = btn_right;
    }
}
