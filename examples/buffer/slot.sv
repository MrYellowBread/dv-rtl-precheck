module bridge(input logic clk, rst, flush, in_valid, out_ready,
              input logic [7:0] in_data, output logic in_ready, out_valid,
              output logic [7:0] out_data);
  slot u_q(.*);
endmodule

module slot(input logic clk, rst, flush, in_valid, out_ready,
            input logic [7:0] in_data, output logic in_ready, out_valid,
            output logic [7:0] out_data);
  assign in_ready = !out_valid || out_ready;
  always_ff @(posedge clk) begin
    if (rst || flush) out_valid <= 0;
    else if (in_ready) out_valid <= in_valid;
    if (in_valid) out_data <= in_data;
  end
endmodule
