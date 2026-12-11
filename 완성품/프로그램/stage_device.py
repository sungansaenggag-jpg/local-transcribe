"""Record observed model placement and forward passes for both PyTorch GPU backends."""
from runtime import Problem


class StageDevice:
    def __init__(self, device, card, handles, versions, backend):
        self.backend = backend
        self.device = device
        self.card = card
        self.handles = handles
        self.versions = versions
        self.forwards = {}
        self.output_types = {}

    def observe(self, model, name):
        import torch
        parameter = next(model.parameters())
        if parameter.device != self.device or parameter.dtype != torch.float32:
            raise Problem("GPU_DEVICE_INVALID", "모델 장치 또는 FP32 정밀도가 다릅니다.", 3)
        self.forwards[name] = 0

        def check_output(module, inputs, result):
            output = result if torch.is_tensor(result) else result.logits if hasattr(result, "logits") else result[0]
            if output.device != self.device:
                raise Problem("GPU_DEVICE_INVALID", "모델 출력이 지정한 GPU에 없습니다.", 3)
            self.forwards[name] += 1
            if self.backend == "nvidia-cuda":
                self.output_types.setdefault(name, set()).add(str(output.dtype))
        model.register_forward_hook(check_output)

    def record(self, model, revision):
        import torch
        torch.cuda.synchronize(self.device)
        options = {"miopen_convolution": False}
        if self.backend == "nvidia-cuda":
            options = dict(output_dtypes={key: sorted(types) for key, types in self.output_types.items()},
                           matmul_allow_tf32=torch.backends.cuda.matmul.allow_tf32,
                           cudnn_allow_tf32=torch.backends.cudnn.allow_tf32)
        return dict(requested_device=self.backend, actual_device=str(self.device), backend="torch-rocm" if self.backend == "amd-rocm" else "torch-cuda",
                    physical_device=self.card, requested_precision="float32", actual_precision="torch.float32",
                    precision_source="model_parameter", model=model, model_revision=revision,
                    cpu_fallback=False, versions=self.versions, gpu_forwards=dict(self.forwards),
                    decoder="ffmpeg-pcm", gpu_reserved_peak_bytes=torch.cuda.max_memory_reserved(self.device),
                    **options)
