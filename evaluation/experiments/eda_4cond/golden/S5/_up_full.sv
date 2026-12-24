module TopModule (
	clk,
	reset,
	q
);
	logic _sv2v_0;
	input logic clk;
	input logic reset;
	output logic [31:0] q;
	logic [31:0] q_next;
	always_comb begin
		if (_sv2v_0)
			;
		q_next = q[31:1];
		q_next[31] = q[0];
		q_next[21] = q_next[21] ^ q[0];
		q_next[1] = q_next[1] ^ q[0];
		q_next[0] = q_next[0] ^ q[0];
	end
	always_ff @(posedge clk)
		if (reset)
			q <= 32'h00000001;
		else
			q <= q_next;
	initial _sv2v_0 = 0;
endmodule