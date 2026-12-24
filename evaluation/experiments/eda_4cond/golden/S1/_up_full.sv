module TopModule (
	in,
	out
);
	logic _sv2v_0;
	input logic [254:0] in;
	output logic [7:0] out;
	always_comb begin
		if (_sv2v_0)
			;
		out = 0;
		begin : sv2v_autoblock_1
			integer i;
			for (i = 0; i < 255; i = i + 1)
				out = out + in[i];
		end
	end
	initial _sv2v_0 = 0;
endmodule