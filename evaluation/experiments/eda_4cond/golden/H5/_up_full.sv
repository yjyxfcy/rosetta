module TopModule (
	in,
	sel,
	out
);
	logic _sv2v_0;
	input logic [7:0] in;
	input logic [2:0] sel;
	output logic [7:0] out;
	always_comb begin
		if (_sv2v_0)
			;
		out = (in >> sel) | (in << (8 - sel));
	end
	initial _sv2v_0 = 0;
endmodule