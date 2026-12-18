"""Background workers: typed queue messages, handlers, and two ways to run them.

    producer --(JSON message)--> SQS queue --> Lambda (AWS)        -> lambda_handler.handler
                                           \\-> `make worker` (local) -> local.main
                                                         both call processing.process_batch

Messages that keep failing are moved by SQS to a dead-letter queue (DLQ) after a set number
of receives (configured in Terraform), where they wait for a human instead of retrying forever.
"""
