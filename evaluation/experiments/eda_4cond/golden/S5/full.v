module TopModule (
	clk,
	reset,
	q
);
	reg _sv2v_0;
	input wire clk;
	input wire reset;
	output reg [31:0] q;
	reg [31:0] q_next;
	always @(*) begin
		if (_sv2v_0)
			;
		q_next = q[31:1];
		q_next[31] = q[0];
		q_next[21] = q_next[21] ^ q[0];
		q_next[1] = q_next[1] ^ q[0];
		q_next[0] = q_next[0] ^ q[0];
	end
	always @(posedge clk)
		if (reset)
			q <= 32'h00000001;
		else
			q <= q_next;
	initial _sv2v_0 = 0;
endmodule