"""Private RTL templates and matching cycle models."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Pair:
    spec: str
    rtl: str
    replacement: str
    initial: dict
    reference: dict
    faulty: dict
    witness: tuple


PAIRS = (
    Pair(
        "Two-entry FIFO. Before each edge, push is accepted when count < 2 and pop when count > 0. Both accepted operations take effect. front is the oldest byte when nonempty, and zero when empty. Reset empties the FIFO.",
        """module UNIT(input logic clk, rst, push, pop, input logic [7:0] din,
    output logic [1:0] count, output logic [7:0] front);
  logic [7:0] mem [0:1];
  logic rd, wr, take, put;
  assign put = push && count < 2;
  assign take = pop && count != 0;
  assign front = count != 0 ? mem[rd] : 8'd0;
  always_ff @(posedge clk) begin
    if (rst) begin count <= 0; rd <= 0; wr <= 0; mem[0] <= 0; mem[1] <= 0; end
    else begin
      if (put) begin mem[wr] <= din; wr <= ~wr; end
      if (take) rd <= ~rd;
@      count <= count + put - take;
    end
  end
endmodule""", "      count <= put ? count + 1'b1 : count - take;",
        {"count": 0, "rd": 0, "wr": 0, "m0": 0, "m1": 0},
        {"+put": "push and count < 2", "+take": "pop and count > 0",
         "m0": "din if put and not wr else m0", "m1": "din if put and wr else m1",
         "rd": "rd ^ take", "wr": "wr ^ put", "count": "count + put - take",
         "=front": "(m1 if rd else m0) if count else 0"},
        {"count": "(count + 1 if put else count - take) & 3"},
        ({"push": 1, "din": "K"}, {"pop": 1, "push": 1, "din": "J"})),
    Pair(
        "One-entry ready/valid register. in_ready is high when empty or if out_ready is high. On acceptance, overwrite data and set valid. An old item delivered without new acceptance clears valid. Reset clears data and validity. Data holds while empty.",
        """module UNIT(input logic clk, rst, in_valid, out_ready,
    input logic [7:0] in_data, output logic in_ready, out_valid,
    output logic [7:0] out_data);
  assign in_ready = !out_valid || out_ready;
  always_ff @(posedge clk) begin
    if (rst) begin out_valid <= 0; out_data <= 0; end
    else if (in_ready) begin
@      out_valid <= in_valid;
      if (in_valid) out_data <= in_data;
    end
  end
endmodule""", "      out_valid <= in_valid && !out_valid;",
        {"out_valid": 0, "out_data": 0},
        {"+ready": "not out_valid or out_ready", "out_valid": "in_valid if ready else out_valid",
         "out_data": "in_data if ready and in_valid else out_data", "=in_ready": "not out_valid or out_ready"},
        {"out_valid": "(in_valid and not out_valid) if ready else out_valid"},
        ({"in_valid": 1, "in_data": "K"}, {"in_valid": 1, "in_data": "J", "out_ready": 1})),
    Pair(
        "Reset enters idle. start in idle enters busy. In busy either done or cancel ends the operation. A cancel suppresses completion even if done is high. complete pulses for one cycle after a non-canceled done edge. busy reflects the current state.",
        """module UNIT(input logic clk, rst, start, done, cancel,
    output logic busy, complete);
  always_ff @(posedge clk) begin
    if (rst) begin busy <= 0; complete <= 0; end
    else begin
      complete <= 0;
      if (!busy && start) busy <= 1;
      if (busy && (done || cancel)) begin
        busy <= 0;
@        complete <= done && !cancel;
      end
    end
  end
endmodule""", "        complete <= done;",
        {"busy": 0, "complete": 0},
        {"busy": "not (done or cancel) if busy else start", "complete": "busy and done and not cancel"},
        {"complete": "busy and done"}, ({"start": 1}, {"done": 1, "cancel": 1})),
    Pair(
        "The CSR resets to zero. A wr with byte_en writes bits 7:4 and clears each low bit whose input bit is one. Hardware may set low bits every cycle, with hardware set dominating simultaneous software clear. Without an enabled write, only hardware sets affect the register.",
        """module UNIT(input logic clk, rst, wr, byte_en,
    input logic [7:0] wdata, input logic [3:0] hw_set,
    output logic [7:0] csr);
  logic do_wr;
  assign do_wr = wr && byte_en;
  always_ff @(posedge clk) begin
    if (rst) csr <= 8'h00;
    else begin
      if (do_wr) csr[7:4] <= wdata[7:4];
@      csr[3:0] <= (csr[3:0] & ~(do_wr ? wdata[3:0] : 4'd0)) | hw_set;
    end
  end
endmodule""", "      csr[3:0] <= (csr[3:0] | hw_set) & ~(do_wr ? wdata[3:0] : 4'd0);",
        {"csr": 0},
        {"+write": "wr and byte_en", "+clr": "(wdata & 15) if write else 0",
         "csr": "((wdata if write else csr) & 240) | ((csr & 15) & ~clr) | hw_set"},
        {"csr": "((wdata if write else csr) & 240) | (((csr & 15) | hw_set) & ~clr)"},
        ({"wr": 1, "byte_en": 1, "wdata": "K", "hw_set": "K4"},)),
    Pair(
        "An event sets its pending bit regardless of mask. ack clears pending bits, with new events taking precedence. irq is high if any pending bit has a mask bit of one. Reset clears pending.",
        """module UNIT(input logic clk, rst, input logic [3:0] events, ack, mask,
    output logic [3:0] pending, output logic irq);
  logic [3:0] unacked;
  assign unacked = pending & ~ack;
  assign irq = |(pending & mask);
  always_ff @(posedge clk) begin
    if (rst) pending <= 0;
@    else pending <= unacked | events;
  end
endmodule""", "    else pending <= unacked | (events & mask);",
        {"pending": 0}, {"pending": "(pending & ~ack) | events", "=irq": "bool(pending & mask)"},
        {"pending": "(pending & ~ack) | (events & mask)"},
        ({"events": "K4"}, {"mask": "K4"})),
    Pair(
        "This AXI write endpoint accepts address and data independently in either order. Each ready is high until its beat is buffered. bvalid is high only after both beats are buffered. Both slots clear on the response edge with bvalid and bready high. Reset empties both slots.",
        """module UNIT(input logic clk, rst, awvalid, wvalid, bready,
    output logic awready, wready, bvalid);
  logic addr_seen, data_seen;
  assign awready = !addr_seen;
  assign wready = !data_seen;
@  assign bvalid = addr_seen && data_seen;
  always_ff @(posedge clk) begin
    if (rst || (bvalid && bready)) begin addr_seen <= 0; data_seen <= 0; end
    else begin
      if (awvalid && awready) addr_seen <= 1;
      if (wvalid && wready) data_seen <= 1;
    end
  end
endmodule""", "  assign bvalid = addr_seen || data_seen;",
        {"addr_seen": 0, "data_seen": 0},
        {"+response": "addr_seen and data_seen",
         "addr_seen": "0 if response and bready else (addr_seen or awvalid)",
         "data_seen": "0 if response and bready else (data_seen or wvalid)",
         "=bvalid": "addr_seen and data_seen", "=awready": "not addr_seen", "=wready": "not data_seen"},
        {"+response": "addr_seen or data_seen", "=bvalid": "addr_seen or data_seen"},
        ({"awvalid": 1},)),
    Pair(
        "An APB register write commits at a rising edge with psel, penable, pwrite, and pready high. pready is high exactly when stall is low. value is zero on reset. Setup, busy access, and reads leave value unchanged.",
        """module UNIT(input logic clk, rst, psel, penable, pwrite, stall,
    input logic [7:0] pwdata, output logic pready, output logic [7:0] value);
  logic commit;
  assign pready = !stall;
@  assign commit = psel && penable && pwrite && pready;
  always_ff @(posedge clk) begin
    if (rst) value <= 0;
    else if (commit) value <= pwdata;
  end
endmodule""", "  assign commit = psel && penable && pwrite;",
        {"value": 0}, {"value": "pwdata if psel and penable and pwrite and not stall else value", "=pready": "not stall"},
        {"value": "pwdata if psel and penable and pwrite else value"},
        ({"psel": 1, "pwrite": 1, "pwdata": "K"}, {"psel": 1, "penable": 1, "pwrite": 1, "stall": 1, "pwdata": "K"})),
    Pair(
        "Reset clears both stages of a two-stage pipeline. Each active edge loads input valid and data into stage one and moves the previous stage one into the output, including bubbles. freeze holds all stages.",
        """module UNIT(input logic clk, rst, freeze, valid_in,
    input logic [7:0] data_in, output logic valid_out, output logic [7:0] data_out);
  logic stage_valid;
  logic [7:0] stage_data;
  always_ff @(posedge clk) begin
    if (rst) begin stage_valid <= 0; valid_out <= 0; stage_data <= 0; data_out <= 0; end
    else begin
      if (!freeze) begin stage_valid <= valid_in; stage_data <= data_in; end
@      if (!freeze) begin valid_out <= stage_valid; data_out <= stage_data; end
    end
  end
endmodule""", "      if (!freeze || stage_valid) begin valid_out <= stage_valid; data_out <= stage_data; end",
        {"stage_valid": 0, "stage_data": 0, "valid_out": 0, "data_out": 0},
        {"stage_valid": "valid_in if not freeze else stage_valid", "stage_data": "data_in if not freeze else stage_data",
         "valid_out": "stage_valid if not freeze else valid_out", "data_out": "stage_data if not freeze else data_out"},
        {"valid_out": "stage_valid if not freeze or stage_valid else valid_out",
         "data_out": "stage_data if not freeze or stage_valid else data_out"},
        ({"valid_in": 1, "data_in": "K"}, {"freeze": 1})),
    Pair(
        "On start while idle load length and set active for nonzero length. Each grant while active transfers one byte and reduces remaining by one. Consuming the last byte clears active and pulses done for one cycle. Reset clears all outputs. A zero-length start causes no pulse.",
        """module UNIT(input logic clk, rst, start, grant, input logic [3:0] length,
    output logic active, done, output logic [3:0] remaining);
  always_ff @(posedge clk) begin
    if (rst) begin active <= 0; done <= 0; remaining <= 0; end
    else begin
      done <= 0;
      if (!active && start) begin active <= length != 0; remaining <= length; end
      if (active && grant) begin
        remaining <= remaining - 1'b1;
@        if (remaining == 1) begin active <= 0; done <= 1; end
      end
    end
  end
endmodule""", "        if (remaining == 0) begin active <= 0; done <= 1; end",
        {"active": 0, "done": 0, "remaining": 0},
        {"+new": "not active and start", "+step": "active and grant", "+last": "remaining == 1",
         "active": "bool(length) if new else (0 if step and last else active)", "done": "step and last",
         "remaining": "length if new else ((remaining - 1) & 15 if step else remaining)"},
        {"+last": "remaining == 0"}, ({"start": 1, "length": 1}, {"grant": 1})),
    Pair(
        "Grant zero or one requester combinationally. With both requesting, give the current preference. Reset favors requester 0. Only take with a grant updates preference to favor the other requester.",
        """module UNIT(input logic clk, rst, take, req0, req1,
    output logic grant0, grant1);
  logic prefer1;
  assign grant0 = req0 && (!req1 || !prefer1);
  assign grant1 = req1 && (!req0 || prefer1);
  always_ff @(posedge clk) begin
    if (rst) prefer1 <= 0;
@    else if (take && (grant0 || grant1)) prefer1 <= grant0;
  end
endmodule""", "    else if (grant0 || grant1) prefer1 <= grant0;",
        {"prefer1": 0},
        {"+g0": "req0 and (not req1 or not prefer1)", "+g1": "req1 and (not req0 or prefer1)",
         "prefer1": "g0 if take and (g0 or g1) else prefer1", "=grant0": "req0 and (not req1 or not prefer1)",
         "=grant1": "req1 and (not req0 or prefer1)"},
        {"prefer1": "g0 if g0 or g1 else prefer1"}, ({"req0": 1, "req1": 1},)),
    Pair(
        "On load, capture raw if sel=0 or cooked if sel=1. The byte is selected by a child module. Reset clears result. Without load, result holds.",
        """module UNIT(input logic clk, rst, load, sel, input logic [7:0] raw, cooked,
    output logic [7:0] result);
  logic [7:0] selected;
@  UNIT_mux u_mux(.sel(sel), .left(raw), .right(cooked), .value(selected));
  always_ff @(posedge clk) begin
    if (rst) result <= 0;
    else if (load) result <= selected;
  end
endmodule
module UNIT_mux(input logic sel, input logic [7:0] left, right,
    output logic [7:0] value);
  assign value = sel ? right : left;
endmodule""", "  UNIT_mux u_mux(.sel(sel), .left(cooked), .right(raw), .value(selected));",
        {"result": 0}, {"result": "(cooked if sel else raw) if load else result"},
        {"result": "(raw if sel else cooked) if load else result"},
        ({"load": 1, "sel": 1, "raw": "K", "cooked": "J"},)),
    Pair(
        "A config write loads shadow. commit copies the pre-edge shadow into active, even when both controls are high. Reset clears both words. Without commit, active holds.",
        """module UNIT(input logic clk, rst, write_cfg, commit,
    input logic [7:0] cfg, output logic [7:0] active);
  logic [7:0] shadow;
  always_ff @(posedge clk) begin
    if (rst) begin shadow <= 0; active <= 0; end
    else begin
      if (write_cfg) shadow <= cfg;
@      if (commit) active <= shadow;
    end
  end
endmodule""", "      if (commit) active <= write_cfg ? cfg : shadow;",
        {"shadow": 0, "active": 0}, {"shadow": "cfg if write_cfg else shadow", "active": "shadow if commit else active"},
        {"active": "(cfg if write_cfg else shadow) if commit else active"},
        ({"write_cfg": 1, "cfg": "K"}, {"write_cfg": 1, "cfg": "J", "commit": 1})),
    Pair(
        "Two-word RAM. rd loads the addressed word into out_data at the edge and wr stores din at its write address. A simultaneous read and write to the same address returns the pre-edge word. With rd=0, out_data holds. Reset clears memory and output.",
        """module UNIT(input logic clk, rst, rd, wr, raddr, waddr,
    input logic [7:0] din, output logic [7:0] out_data);
  logic [7:0] words [0:1];
  always_ff @(posedge clk) begin
    if (rst) begin words[0] <= 0; words[1] <= 0; out_data <= 0; end
    else begin
      if (wr) words[waddr] <= din;
@      if (rd) out_data <= words[raddr];
    end
  end
endmodule""", "      if (rd) out_data <= wr && raddr == waddr ? din : words[raddr];",
        {"m0": 0, "m1": 0, "out_data": 0},
        {"m0": "din if wr and not waddr else m0", "m1": "din if wr and waddr else m1",
         "out_data": "(m1 if raddr else m0) if rd else out_data"},
        {"out_data": "(din if wr and raddr == waddr else (m1 if raddr else m0)) if rd else out_data"},
        ({"wr": 1, "waddr": 1, "din": "K"}, {"rd": 1, "wr": 1, "raddr": 1, "waddr": 1, "din": "J"})),
    Pair(
        "An enabled edge adds increment to total and clamps at 255 on overflow. An idle edge holds total. Reset clears total. Values are unsigned bytes.",
        """module UNIT(input logic clk, rst, en, input logic [7:0] increment,
    output logic [7:0] total);
  logic [8:0] sum;
  assign sum = {1'b0, total} + {1'b0, increment};
  always_ff @(posedge clk) begin
    if (rst) total <= 0;
@    else if (en) total <= sum[8] ? 8'hff : sum[7:0];
  end
endmodule""", "    else if (en) total <= sum[7:0];",
        {"total": 0}, {"total": "min(255, total + increment) if en else total"},
        {"total": "(total + increment) & 255 if en else total"},
        ({"en": 1, "increment": "K"}, {"en": 1, "increment": 255})),
    Pair(
        "An enabled edge stores the signed 8-bit arithmetic mean of a and b, rounded toward negative infinity. Intermediate addition uses 9 bits. Reset clears mean. A disabled edge holds mean. Bytes use two's complement.",
        """module UNIT(input logic clk, rst, en, input logic signed [7:0] a, b,
    output logic signed [7:0] mean);
  logic signed [8:0] sum;
  assign sum = {a[7], a} + {b[7], b};
  always_ff @(posedge clk) begin
    if (rst) mean <= 0;
@    else if (en) mean <= sum >>> 1;
  end
endmodule""", "    else if (en) mean <= $signed({a[7], a} - {b[7], b}) >>> 1;",
        {"mean": 0}, {"+aa": "a - 256 if a & 128 else a", "+bb": "b - 256 if b & 128 else b",
                      "mean": "((aa + bb) // 2) & 255 if en else mean"},
        {"mean": "((aa - bb) // 2) & 255 if en else mean"}, ({"en": 1, "a": "K", "b": "J"},)),
    Pair(
        "Load and reset clear elapsed and expired. Later tick edges increment elapsed until it reaches LIMIT (LIM). expired is high from the edge first reaching LIMIT until load or reset.",
        """module UNIT(input logic clk, rst, load, tick,
    output logic [3:0] elapsed, output logic expired);
  localparam [3:0] LIMIT = 4'dLIM;
  always_ff @(posedge clk) begin
    if (rst || load) begin elapsed <= 0; expired <= 0; end
    else if (tick && !expired) begin
      if (elapsed < LIMIT) elapsed <= elapsed + 1'b1;
@      if (elapsed == LIMIT-1'b1) expired <= 1'b1;
    end
  end
endmodule""", "      if (elapsed == LIMIT) expired <= 1'b1;",
        {"elapsed": 0, "expired": 0},
        {"elapsed": "0 if load else (elapsed + 1 if tick and not expired and elapsed < LIM else elapsed)",
         "expired": "0 if load else (expired or (tick and elapsed == LIM - 1))"},
        {"expired": "0 if load else (expired or (tick and elapsed == LIM))"}, ({"tick": "TICKS"},)),
    Pair(
        "mode=0 always selects the raw byte. In mode=1 select decoded unless bypass is asserted, when raw is selected. An enabled edge stores the selected byte. Reset clears y. Without en, y holds.",
        """module UNIT(input logic clk, rst, en, mode, bypass, input logic [7:0] raw, decoded,
    output logic [7:0] y);
  logic decode;
  logic [7:0] selected;
@  assign decode = mode && !bypass;
  assign selected = decode ? decoded : raw;
  always_ff @(posedge clk) begin
    if (rst) y <= 0;
    else if (en) y <= selected;
  end
endmodule""", "  assign decode = mode;",
        {"y": 0}, {"y": "(decoded if mode and not bypass else raw) if en else y"},
        {"y": "(decoded if mode else raw) if en else y"},
        ({"en": 1, "mode": 1, "bypass": 1, "raw": "K", "decoded": "J"},)),
    Pair(
        "Each pulse adds a credit and each request consumes one when pre-edge credits is nonzero. Both operations can take effect together. grant pulses for accepted requests. Increments at full are ignored unless a credit is consumed on the same edge. Reset clears both outputs.",
        """module UNIT(input logic clk, rst, pulse, request,
    output logic [2:0] credits, output logic grant);
  logic use_credit, add_credit;
  assign use_credit = request && credits != 0;
  assign add_credit = pulse && ((credits < 7) || use_credit);
  always_ff @(posedge clk) begin
    if (rst) begin credits <= 0; grant <= 0; end
    else begin
@      credits <= credits + add_credit - use_credit;
      grant <= use_credit;
    end
  end
endmodule""", "      credits <= add_credit ? credits + 1'b1 : credits - use_credit;",
        {"credits": 0, "grant": 0}, {"+use": "request and credits > 0", "+add": "pulse and (credits < 7 or use)",
         "credits": "credits + add - use", "grant": "use"},
        {"credits": "(credits + 1 if add else credits - use) & 7"}, ({"pulse": 1}, {"pulse": 1, "request": 1})),
    Pair(
        "copy fills dest with the current input and sets valid. invalidate clears valid. copy takes priority if both are asserted. Without copy, data holds. With neither, valid holds. Reset clears valid and dest.",
        """module UNIT(input logic clk, rst, copy, invalidate, input logic [7:0] input_word,
    output logic valid, output logic [7:0] dest);
  always_ff @(posedge clk) begin
    if (rst) begin valid <= 0; dest <= 0; end
    else begin
@      if (copy || invalidate) valid <= copy;
      if (copy) dest <= input_word;
    end
  end
endmodule""", "      if (copy || invalidate) valid <= !invalidate;",
        {"valid": 0, "dest": 0}, {"valid": "copy if copy or invalidate else valid", "dest": "input_word if copy else dest"},
        {"valid": "not invalidate if copy or invalidate else valid"}, ({"copy": 1, "invalidate": 1, "input_word": "K"},)),
    Pair(
        "An enabled write updates the addressed upper nibble when sel=1 and the lower nibble when sel=0. The other nibble holds. Both nibbles hold with no write. Reset clears both nibbles.",
        """module UNIT(input logic clk, rst, write_en, sel, input logic [3:0] data,
    output logic [7:0] value);
  always_ff @(posedge clk) begin
    if (rst) value <= 0;
    else if (write_en) begin
@      if (sel) value[7:4] <= data;
      else value[3:0] <= data;
    end
  end
endmodule""", "      if (sel) value <= {data, 4'd0};",
        {"value": 0}, {"value": "((data << 4) | (value & 15) if sel else (value & 240) | data) if write_en else value"},
        {"value": "((data << 4) if sel else (value & 240) | data) if write_en else value"},
        ({"write_en": 1, "data": "K4"}, {"write_en": 1, "sel": 1, "data": "J4"})),
)
