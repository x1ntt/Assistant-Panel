<?php

declare(strict_types=1);

namespace TypechoPlugin\PersonalApiV2\Core;

final class ApiError extends \RuntimeException
{
    public string $errorCode;

    public function __construct(int $status, string $errorCode, string $message)
    {
        parent::__construct($message, $status);
        $this->errorCode = $errorCode;
    }
}
