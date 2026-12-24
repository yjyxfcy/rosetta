module TopModule (
	in,
	out,
	valid
);
	logic _sv2v_0;
	input logic [7:0] in;
	output logic [2:0] out;
	output logic valid;
	integer i;
	always_comb begin
		if (_sv2v_0)
			;
		out = 3'd0;
		valid = 1'b0;
		for (i = 0; i < 8; i = i + 1)
			if (in[i]) begin
				out = i[2:0];
				valid = 1'b1;
			end
	end
	initial _sv2v_0 = 0;
endmodule