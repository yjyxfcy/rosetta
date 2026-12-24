module TopModule (
	clk,
	reset,
	q
);
	logic _sv2v_0;
	input logic clk;
	input logic reset;
	output logic [7:0] q;
	logic [7:0] bin;
	always_ff @(posedge clk)
		if (reset)
			bin <= 8'd0;
		else
			bin <= bin + 8'd1;
	always_comb begin
		if (_sv2v_0)
			;
		q = bin ^ (bin >> 1);
	end
	initial _sv2v_0 = 0;
endmodule