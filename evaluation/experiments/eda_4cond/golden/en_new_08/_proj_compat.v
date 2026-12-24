module TopModule (
	clk,
	areset,
	req,
	ack,
	count
);
	input clk;
	input areset;
	input req;
	input ack;
	output reg [3:0] count;
	wire handshake = req & ack;
	always @(posedge clk or posedge areset)
		if (areset)
			count <= 4'd0;
		else if (handshake)
			count <= count + 4'd1;
endmodule