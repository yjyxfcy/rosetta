module TopModule (
  input logic [254:0] in,
  output logic [7:0] out
);

  always_comb begin
    out = 0;
    for (integer i = 0; i < 255; i = i + 1)
      out = out + in[i];
  end

  always_comb begin
    assert (out <= 8'd255);
  end

endmodule
